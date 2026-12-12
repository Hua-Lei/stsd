'''任务级钩子的配置解析。

钩子配置位于项目 ``web_config['hooks']``，完全可选。这里只做形状校验，
不访问网络；配置问题统一抛 ``HookFailed``，由执行器按“钩子失败”处理。
'''

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import HookFailed
from .ports import HookSpec

_ALLOWED_METHODS = frozenset({'POST', 'DELETE', 'PUT', 'GET'})
_DEFAULT_TIMEOUT = 15.0
_MAX_TIMEOUT = 120.0


def parse_hook(
    web_config: Mapping[str, Any] | None, name: str
) -> HookSpec | None:
    '''读取 ``web_config['hooks'][name]``；未配置时返回 None。'''

    if not isinstance(web_config, Mapping):
        return None
    hooks = web_config.get('hooks')
    if hooks is None:
        return None
    if not isinstance(hooks, Mapping):
        raise HookFailed('web_config.hooks must be a mapping')
    return _parse_spec(hooks.get(name), name)


def _parse_spec(raw: object, name: str) -> HookSpec | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise HookFailed(f'{name} hook must be a mapping')

    url = raw.get('url')
    if not isinstance(url, str) or not url.strip():
        raise HookFailed(f'{name} hook requires a non-empty url')

    method = raw.get('method', 'POST')
    if not isinstance(method, str):
        raise HookFailed(_method_message(name))
    normalized_method = method.strip().upper()
    if normalized_method not in _ALLOWED_METHODS:
        raise HookFailed(_method_message(name))

    headers = raw.get('headers', {})
    if not isinstance(headers, Mapping) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in headers.items()
    ):
        raise HookFailed(f'{name} hook headers must be a string mapping')

    return HookSpec(
        url=url.strip(),
        method=normalized_method,
        headers=dict(headers),
        timeout=_timeout(raw.get('timeout', _DEFAULT_TIMEOUT), name),
    )


def _timeout(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HookFailed(f'{name} hook timeout must be a number')
    if value <= 0:
        raise HookFailed(f'{name} hook timeout must be positive')
    return min(float(value), _MAX_TIMEOUT)


def _method_message(name: str) -> str:
    allowed = ', '.join(sorted(_ALLOWED_METHODS))
    return f'{name} hook method must be one of {allowed}'
