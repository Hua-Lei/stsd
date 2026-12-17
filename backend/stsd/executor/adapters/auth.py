'''被测应用的 HTTP 鉴权解析适配器。

读取环境上的 ``auth_profiles``，在每次 Run 开始前解析出请求头与环境变量；
静态令牌直接使用，HTTP 登录用 ``httpx`` 发一次请求换取 Token 或 Cookie。
失败原因只描述可公开的失败类别，不包含密码、Token 或登录响应正文。
'''

from __future__ import annotations

import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

import httpx

from stsd.executor.errors import AuthResolveFailed
from stsd.executor.ports import AuthResolver, ResolvedAuth
from stsd.shared.env_config import (
    AuthProfileConfig,
    EnvironmentConfig,
    is_masked_value,
)


class HttpAuthResolver(AuthResolver):
    '''支持 bearer、api_key 与 http_login 的角色鉴权解析器。'''

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._transport = transport
        self._client = client

    def resolve(
        self, environment: EnvironmentConfig, *, run_id: str
    ) -> ResolvedAuth:
        env_vars: dict[str, str] = {}
        secrets: list[str] = []
        for role in sorted(environment.auth_profiles):
            profile = environment.auth_profiles[role]
            headers, raw_token = self._resolve_profile(
                environment, role, profile
            )
            prefix = f'STSD_AUTH_{role.upper()}'
            env_vars[f'{prefix}_HEADERS'] = json.dumps(
                dict(headers), ensure_ascii=False
            )
            env_vars[f'{prefix}_TOKEN'] = raw_token
            for candidate in (raw_token, *headers.values()):
                if (
                    isinstance(candidate, str)
                    and len(candidate) >= 6
                    and candidate not in secrets
                ):
                    secrets.append(candidate)
        return ResolvedAuth(
            env_vars=MappingProxyType(env_vars),
            secret_values=tuple(secrets),
        )

    def _resolve_profile(
        self,
        environment: EnvironmentConfig,
        role: str,
        profile: AuthProfileConfig,
    ) -> tuple[dict[str, str], str]:
        if profile.kind == 'bearer' or profile.kind == 'api_key':
            if not profile.token or is_masked_value(profile.token):
                raise AuthResolveFailed(role, 'token is not configured')
            header_value = f'{profile.header_prefix}{profile.token}'
            return {profile.header_name: header_value}, profile.token
        if profile.kind == 'http_login':
            return self._http_login(environment, role, profile)
        raise AuthResolveFailed(role, 'unsupported auth profile kind')

    def _http_login(
        self,
        environment: EnvironmentConfig,
        role: str,
        profile: AuthProfileConfig,
    ) -> tuple[dict[str, str], str]:
        url = _login_url(environment, role, profile)
        body = profile.to_dict()['body']
        request_headers = dict(profile.headers)
        response = self._request(
            role,
            profile,
            url,
            request_headers,
            body if body else None,
        )
        if not 200 <= response.status_code < 300:
            raise AuthResolveFailed(
                role, f'login failed with HTTP {response.status_code}'
            )
        if profile.extract_mode == 'json':
            return self._extract_json(role, profile, response)
        if profile.extract_mode == 'cookie':
            return self._extract_cookie(role, profile, response)
        raise AuthResolveFailed(role, 'unsupported extract mode')

    def _request(
        self,
        role: str,
        profile: AuthProfileConfig,
        url: str,
        headers: Mapping[str, str],
        body: Mapping[str, Any] | None,
    ) -> httpx.Response:
        try:
            if self._client is not None:
                return self._client.request(
                    profile.method,
                    url,
                    headers=dict(headers),
                    json=body,
                    timeout=profile.timeout_seconds,
                )
            with httpx.Client(
                transport=self._transport,
                timeout=profile.timeout_seconds,
                trust_env=False,
            ) as client:
                return client.request(
                    profile.method,
                    url,
                    headers=dict(headers),
                    json=body,
                    timeout=profile.timeout_seconds,
                )
        except httpx.TimeoutException:
            raise AuthResolveFailed(role, 'login request timeout') from None
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise AuthResolveFailed(
                role, f'login request failed: {type(exc).__name__}'
            ) from None

    def _extract_json(
        self,
        role: str,
        profile: AuthProfileConfig,
        response: httpx.Response,
    ) -> tuple[dict[str, str], str]:
        try:
            payload = response.json()
        except ValueError:
            raise AuthResolveFailed(
                role, 'login response is not valid JSON'
            ) from None
        current: object = payload
        for part in profile.token_path.split('.'):
            if not isinstance(current, Mapping) or part not in current:
                raise AuthResolveFailed(
                    role,
                    f'token_path {profile.token_path!r} not found in '
                    'login response',
                )
            current = current[part]
        if not isinstance(current, str) or not current.strip():
            raise AuthResolveFailed(
                role,
                f'token_path {profile.token_path!r} did not resolve to a '
                'non-empty string',
            )
        return {
            profile.header_name: f'{profile.header_prefix}{current}'
        }, current

    def _extract_cookie(
        self,
        role: str,
        profile: AuthProfileConfig,
        response: httpx.Response,
    ) -> tuple[dict[str, str], str]:
        if profile.cookie_name == '*':
            pairs = list(response.cookies.items())
            if not pairs:
                raise AuthResolveFailed(
                    role, 'login response did not set any cookies'
                )
            cookie_header = '; '.join(
                f'{name}={value}' for name, value in pairs
            )
        else:
            value = response.cookies.get(profile.cookie_name)
            if value is None:
                raise AuthResolveFailed(
                    role,
                    f'cookie {profile.cookie_name!r} not found in '
                    'login response',
                )
            cookie_header = f'{profile.cookie_name}={value}'
        return {'Cookie': cookie_header}, cookie_header


def _login_url(
    environment: EnvironmentConfig,
    role: str,
    profile: AuthProfileConfig,
) -> str:
    login_url = profile.login_url
    if login_url.startswith('/'):
        base_url = environment.base_url.strip()
        if not base_url:
            raise AuthResolveFailed(
                role,
                'login_url is relative but environment base_url is empty',
            )
        return base_url.rstrip('/') + login_url
    return login_url
