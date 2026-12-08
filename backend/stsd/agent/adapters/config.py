'''模型连接配置的持久化与动态客户端。

``LLMConfigStore`` 把连接参数（协议、模型、地址、密钥、超时、输出上限）存进
一个 JSON 文件；文件不存在时用环境变量提供的初值。``ConfigurableLLMClient``
在每次开始一轮流时读取当前配置，按协议选择适配器，配置变化后自动重建底层
客户端。密钥只写入文件，不进入任何读模型。
'''

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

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
    timeout: float = 60.0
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
    '''文件持久化的模型连接配置；``path=None`` 时只保存在内存。'''

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        defaults: LLMConnectionConfig | None = None,
    ) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._defaults = normalize_config(
            defaults or LLMConnectionConfig()
        )
        with self._lock:
            self._config = self._load()

    def read(self) -> LLMConnectionConfig:
        with self._lock:
            return self._config

    def update(self, config: LLMConnectionConfig) -> LLMConnectionConfig:
        '''校验并落盘；写盘失败时不改变内存中的配置。'''

        normalized = normalize_config(config)
        with self._lock:
            self._persist(normalized)
            self._config = normalized
            return self._config

    def _load(self) -> LLMConnectionConfig:
        if self._path is None or not self._path.exists():
            return self._defaults
        try:
            raw = json.loads(self._path.read_text(encoding='utf-8'))
            return _from_mapping(raw, self._defaults)
        except (OSError, ValueError, InvalidArgument) as exc:
            logger.warning(
                'ignoring invalid LLM config at %s: %s', self._path, exc
            )
            return self._defaults

    def _persist(self, config: LLMConnectionConfig) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_name(self._path.name + '.tmp')
        temp.write_text(
            json.dumps(asdict(config), ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        temp.replace(self._path)


class ConfigurableLLMClient:
    '''按当前配置选协议的 ``LLMClient`` 门面。'''

    def __init__(self, store: LLMConfigStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._config: LLMConnectionConfig | None = None
        self._client: LLMClient | None = None

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        return self._client_for_current().stream(request)

    def _client_for_current(self) -> LLMClient:
        config = self._store.read()
        with self._lock:
            if self._client is None or config != self._config:
                self._client = build_llm_client(config)
                self._config = config
            return self._client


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


def _from_mapping(
    raw: object, fallback: LLMConnectionConfig
) -> LLMConnectionConfig:
    if not isinstance(raw, Mapping):
        raise ValueError('config file must contain a JSON object')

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

    return normalize_config(
        LLMConnectionConfig(
            protocol=text('protocol', fallback.protocol),
            model=text('model', fallback.model),
            base_url=optional('base_url', fallback.base_url),
            api_key=optional('api_key', fallback.api_key),
            timeout=number('timeout', fallback.timeout),
            max_tokens=integer('max_tokens', fallback.max_tokens),
        )
    )


def _optional_text(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None
