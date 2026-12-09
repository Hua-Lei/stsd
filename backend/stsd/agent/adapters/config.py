'''模型连接配置的持久化与动态客户端。

``LLMConfigStore`` 以 ``(project_id, actor_id)`` 为键保存连接参数（协议、模型、
地址、密钥、超时、输出上限）。没有单独配置的项目成员回退到文件里的
``defaults``，再回退到环境变量初值。旧的单份配置会迁移成 ``defaults``。
``ConfigurableLLMClient`` 按请求携带的作用域读取配置，按协议选择适配器，
某个键的配置变化只重建它自己的客户端。密钥不进入任何读模型。
'''

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from stsd.agent.adapters.anthropic import AnthropicCompatibleClient
from stsd.agent.adapters.llm import OpenAICompatibleClient
from stsd.agent.errors import InvalidArgument
from stsd.agent.ports import LLMClient, LLMEvent, LLMRequest

logger = logging.getLogger(__name__)

SUPPORTED_PROTOCOLS: tuple[str, ...] = ('openai', 'anthropic')


@dataclass(frozen=True)
class LLMConnectionConfig:
    '''一份完整的模型连接参数。'''

    protocol: str = 'openai'
    model: str = ''
    base_url: str | None = None
    api_key: str | None = None
    timeout: float = 180.0
    max_tokens: int = 4096


def normalize_config(config: LLMConnectionConfig) -> LLMConnectionConfig:
    '''校验并规范化连接参数；不合法时抛 ``InvalidArgument``。'''

    protocol = str(config.protocol or '').strip().lower() or 'openai'
    if protocol not in SUPPORTED_PROTOCOLS:
        raise InvalidArgument(
            "protocol must be 'openai' or 'anthropic'"
        )
    if (
        isinstance(config.timeout, bool)
        or not isinstance(config.timeout, (int, float))
        or config.timeout <= 0
    ):
        raise InvalidArgument('LLM timeout must be positive')
    if (
        isinstance(config.max_tokens, bool)
        or not isinstance(config.max_tokens, int)
        or config.max_tokens < 1
    ):
        raise InvalidArgument('LLM max_tokens must be a positive integer')
    return LLMConnectionConfig(
        protocol=protocol,
        model=config.model.strip() if isinstance(config.model, str) else '',
        base_url=_optional_text(config.base_url),
        api_key=_optional_text(config.api_key),
        timeout=float(config.timeout),
        max_tokens=config.max_tokens,
    )


class LLMConfigStore:
    '''文件持久化的模型连接配置；``path=None`` 时只保存在内存。

    同一 ``(project_id, actor_id)`` 的配置互相独立；未配置时返回文件里的
    ``defaults``，再回退到构造时传入的环境变量初值。
    '''

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        defaults: LLMConnectionConfig | None = None,
    ) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._env_defaults = normalize_config(
            defaults or LLMConnectionConfig()
        )
        self._explicit_defaults: LLMConnectionConfig | None = None
        self._configs: dict[str, dict[str, LLMConnectionConfig]] = {}
        with self._lock:
            self._load()

    @property
    def defaults(self) -> LLMConnectionConfig:
        return self._explicit_defaults or self._env_defaults

    def read(
        self, project_id: str = '', actor_id: str = ''
    ) -> LLMConnectionConfig:
        with self._lock:
            return (
                self._configs.get(project_id, {}).get(actor_id)
                or self.defaults
            )

    def update(
        self, project_id: str, actor_id: str, config: LLMConnectionConfig
    ) -> LLMConnectionConfig:
        '''校验并落盘；写盘失败时不改变内存中的配置。'''

        normalized = normalize_config(config)
        with self._lock:
            next_configs = {
                project: dict(actors)
                for project, actors in self._configs.items()
            }
            next_configs.setdefault(project_id, {})[actor_id] = normalized
            self._persist(next_configs)
            self._configs = next_configs
            return normalized

    # ------------------------------------------------------------------
    # 读写文件
    # ------------------------------------------------------------------
    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            logger.warning(
                'ignoring invalid LLM config at %s: %s', self._path, exc
            )
            return
        if not isinstance(raw, Mapping):
            logger.warning(
                'ignoring invalid LLM config at %s: not an object',
                self._path,
            )
            return
        if 'projects' in raw or 'defaults' in raw:
            self._explicit_defaults = _parse_defaults(raw.get('defaults'))
            self._configs = _parse_projects(raw.get('projects'))
            return
        # 旧版本把唯一一份配置直接放在文件顶层，迁移成 fallback。
        try:
            self._explicit_defaults = normalize_config(
                _config_from_mapping(raw, self._env_defaults)
            )
        except InvalidArgument as exc:
            logger.warning(
                'ignoring invalid LLM config at %s: %s', self._path, exc
            )

    def _persist(
        self, configs: dict[str, dict[str, LLMConnectionConfig]]
    ) -> None:
        if self._path is None:
            return
        data: dict[str, Any] = {}
        if self._explicit_defaults is not None:
            data['defaults'] = asdict(self._explicit_defaults)
        data['projects'] = {
            project: {
                'actors': {
                    actor: asdict(config)
                    for actor, config in actors.items()
                }
            }
            for project, actors in configs.items()
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_name(self._path.name + '.tmp')
        temp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        temp.replace(self._path)


class ConfigurableLLMClient:
    '''按请求作用域选配置与协议的 ``LLMClient`` 门面。'''

    def __init__(self, store: LLMConfigStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._clients: dict[
            tuple[str, str], tuple[LLMConnectionConfig, LLMClient]
        ] = {}

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        key = (request.project_id, request.actor_id)
        config = self._store.read(*key)
        with self._lock:
            cached = self._clients.get(key)
            if cached is None or cached[0] != config:
                cached = (config, build_llm_client(config))
                self._clients[key] = cached
        return cached[1].stream(request)


def build_llm_client(config: LLMConnectionConfig) -> LLMClient:
    '''按协议构造具体适配器；调用方负责先规范化配置。'''

    if config.protocol == 'anthropic':
        return AnthropicCompatibleClient(
            model=config.model,
            base_url=config.base_url,
            api_key=config.api_key,
            timeout=config.timeout,
            max_tokens=config.max_tokens,
        )
    return OpenAICompatibleClient(
        model=config.model,
        base_url=config.base_url,
        api_key=config.api_key,
        timeout=config.timeout,
    )


# ---------------------------------------------------------------------------
# 文件解析
# ---------------------------------------------------------------------------
def _parse_defaults(raw: object) -> LLMConnectionConfig | None:
    if not isinstance(raw, Mapping):
        return None
    try:
        return normalize_config(
            _config_from_mapping(raw, LLMConnectionConfig())
        )
    except InvalidArgument as exc:
        logger.warning('ignoring invalid LLM defaults: %s', exc)
        return None


def _parse_projects(
    raw: object,
) -> dict[str, dict[str, LLMConnectionConfig]]:
    if not isinstance(raw, Mapping):
        return {}
    configs: dict[str, dict[str, LLMConnectionConfig]] = {}
    for project_id, project in raw.items():
        actors = project.get('actors') if isinstance(project, Mapping) else None
        if not isinstance(actors, Mapping):
            continue
        parsed: dict[str, LLMConnectionConfig] = {}
        for actor_id, entry in actors.items():
            if not isinstance(entry, Mapping):
                continue
            try:
                parsed[str(actor_id)] = normalize_config(
                    _config_from_mapping(entry, LLMConnectionConfig())
                )
            except InvalidArgument as exc:
                logger.warning(
                    'ignoring invalid LLM config for %s/%s: %s',
                    project_id,
                    actor_id,
                    exc,
                )
        if parsed:
            configs[str(project_id)] = parsed
    return configs


def _config_from_mapping(
    raw: Mapping[Any, Any], fallback: LLMConnectionConfig
) -> LLMConnectionConfig:
    def text(key: str, default: str) -> str:
        value = raw.get(key, default)
        return value if isinstance(value, str) else default

    def optional(key: str, default: str | None) -> str | None:
        value = raw.get(key, default)
        if value is None:
            return None
        return value if isinstance(value, str) else default

    def number(key: str, default: float) -> float:
        value = raw.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        return float(value)

    def integer(key: str, default: int) -> int:
        value = raw.get(key, default)
        return value if isinstance(value, int) else default

    return LLMConnectionConfig(
        protocol=text('protocol', fallback.protocol),
        model=text('model', fallback.model),
        base_url=optional('base_url', fallback.base_url),
        api_key=optional('api_key', fallback.api_key),
        timeout=number('timeout', fallback.timeout),
        max_tokens=integer('max_tokens', fallback.max_tokens),
    )


def _optional_text(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None
