'''任务级钩子的 HTTP 适配器。'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from ..errors import HookFailed
from ..ports import HookSpec

_BODY_LIMIT = 500
_JSON_METHODS = frozenset({'POST', 'PUT', 'DELETE'})


class HttpHookCaller:
    '''用 httpx 调用 Webhook，把传输错误与非 2xx 响应转成 HookFailed。

    钩子是平台直连受控测试环境的控制面，不读取宿主机的代理环境变量。
    '''

    def invoke(
        self,
        hook: HookSpec,
        *,
        run_id: str,
        test_prefix: str,
        task_id: str,
        auth_roles: Sequence[str] = (),
    ) -> None:
        method = hook.method.strip().upper()
        payload: dict[str, Any] = {
            'run_id': run_id,
            'test_prefix': test_prefix,
            'task_id': task_id,
        }
        if hook.auth_role:
            payload['auth_role'] = hook.auth_role
        if auth_roles:
            payload['auth_roles'] = list(auth_roles)
        try:
            with httpx.Client(
                timeout=hook.timeout, trust_env=False
            ) as client:
                response = client.request(
                    method,
                    hook.url,
                    headers=_request_headers(
                        hook.headers, payload, auth_role=hook.auth_role
                    ),
                    json=payload if method in _JSON_METHODS else None,
                )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise HookFailed(
                f'{method} {hook.url} failed: {type(exc).__name__}: {exc}'
            ) from exc

        if not 200 <= response.status_code < 300:
            raise HookFailed(
                f'{method} {hook.url} returned HTTP '
                f'{response.status_code}: {_excerpt(response.text)}'
            )


def _request_headers(
    configured: Mapping[str, str],
    payload: Mapping[str, Any],
    *,
    auth_role: str = '',
) -> dict[str, str]:
    builtin = {
        'X-STSD-Run-Id': str(payload['run_id']),
        'X-STSD-Test-Prefix': str(payload['test_prefix']),
        'X-STSD-Task-Id': str(payload['task_id']),
    }
    if auth_role:
        builtin['X-STSD-Auth-Role'] = auth_role
    configured_names = {name.lower() for name in configured}
    headers = {
        name: value
        for name, value in builtin.items()
        if name.lower() not in configured_names
    }
    headers.update(configured)
    return headers


def _excerpt(text: str) -> str:
    return text[:_BODY_LIMIT] if text else '（空响应体）'
