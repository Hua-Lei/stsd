'''项目 ``web_config`` 的强类型值对象。

项目配置统一保存为多环境结构
``{"default_env_id": "...", "environments": [...]}``。这里定义不可变的
Hook、环境与项目环境集合，并统一负责校验、脱敏、密钥合并与运行绑定解析。
'''

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

REDACTED = '***REDACTED***'

_ALLOWED_HOOK_METHODS = frozenset({'GET', 'POST', 'PUT', 'DELETE'})
_DEFAULT_HOOK_TIMEOUT = 15.0
_MAX_HOOK_TIMEOUT = 120.0

_SENSITIVE_HEADERS = frozenset(
    {
        'authorization',
        'cookie',
        'set-cookie',
        'x-api-key',
        'proxy-authorization',
    }
)
_SENSITIVE_PARTS = (
    'token',
    'secret',
    'password',
    'passwd',
    'credential',
    'authorization',
    'cookie',
)

_ENV_ID_PATTERN = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
_AUTH_ROLE_PATTERN = re.compile(r'^[a-z][a-z0-9_]{0,31}$')
_AUTH_KINDS = frozenset({'bearer', 'api_key', 'http_login'})
_AUTH_LOGIN_METHODS = frozenset({'POST', 'PUT', 'GET'})
_AUTH_EXTRACT_MODES = frozenset({'json', 'cookie'})
_AUTH_REGISTER_MODES = frozenset({'on_missing', 'always'})
_DEFAULT_AUTH_TIMEOUT = 15.0
_MAX_AUTH_TIMEOUT = 60.0
_UNSET = object()

_BUILTIN_RUNTIME_BINDINGS = frozenset(
    {'STSD_RUN_ID', 'STSD_TEST_PREFIX', 'STSD_AUTH_ROLES'}
)


def canonical_binding_key(name: str) -> str:
    '''把绑定名规范化为注入沙箱后的环境变量名（与 pytest 适配器一致）。'''

    if name.upper().startswith('STSD_'):
        key = re.sub(r'[^A-Za-z0-9_]', '_', name).upper()
        return key
    key = re.sub(r'[^A-Za-z0-9]', '_', name).strip('_').upper()
    return f'STSD_{key}' if key else ''


class InvalidEnvironmentConfig(ValueError):
    '''环境配置的形状或取值不合法。'''


def is_sensitive_name(name: object) -> bool:
    '''按名称判断变量或请求头是否敏感。'''

    lowered = str(name).strip().lower()
    if lowered in _SENSITIVE_HEADERS:
        return True
    if any(part in lowered for part in _SENSITIVE_PARTS):
        return True
    segments = [s for s in re.split(r'[^a-z0-9]+', lowered) if s]
    return 'key' in segments or 'apikey' in segments


def masked_value(value: str) -> dict[str, Any]:
    '''把敏感值转换成对外脱敏形态。'''

    text = str(value)
    if not text:
        hint = ''
    elif len(text) > 4:
        hint = '****' + text[-4:]
    else:
        hint = '****'
    return {'value': None, 'is_set': bool(text), 'hint': hint}


def is_masked_value(value: object) -> bool:
    '''判断一个写入值是否表示“保留原值”的脱敏占位符。'''

    if isinstance(value, str):
        return value == REDACTED
    if isinstance(value, Mapping):
        return (
            value.get('value') is None
            and ('is_set' in value or 'hint' in value)
        )
    return False


def valid_env_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ENV_ID_PATTERN.match(value.strip()))


def _normalize_secret_mapping(
    raw: object, field_name: str
) -> MappingProxyType[str, str]:
    if not isinstance(raw, Mapping):
        raise InvalidEnvironmentConfig(f'{field_name} must be a mapping')
    normalized: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise InvalidEnvironmentConfig(
                f'{field_name} keys must be non-empty strings'
            )
        if value is None or is_masked_value(value):
            normalized[key] = REDACTED
        elif isinstance(value, str):
            normalized[key] = value
        else:
            raise InvalidEnvironmentConfig(
                f'{field_name} value for {key!r} must be a string, null or '
                'a masked placeholder'
            )
    return MappingProxyType(normalized)


def _merge_secret_mapping(
    incoming: Mapping[str, str],
    old: Mapping[str, str] | None,
) -> dict[str, str]:
    previous = old if isinstance(old, Mapping) else {}
    merged: dict[str, str] = {}
    for key, value in incoming.items():
        if is_masked_value(value):
            old_value = previous.get(key)
            if isinstance(old_value, str):
                merged[key] = old_value
        else:
            merged[key] = value
    return merged


def _freeze_body_scalar(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise InvalidEnvironmentConfig(
        'auth profile body must contain JSON values'
    )


def _normalize_body_value(value: object) -> object:
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise InvalidEnvironmentConfig(
                    'auth profile body keys must be non-empty strings'
                )
            if is_sensitive_name(key):
                if item is None or is_masked_value(item):
                    normalized[key] = REDACTED
                elif isinstance(item, Mapping):
                    normalized[key] = _normalize_body_value(item)
                elif isinstance(item, (list, tuple)):
                    normalized[key] = tuple(
                        _normalize_body_value(part) for part in item
                    )
                else:
                    normalized[key] = _freeze_body_scalar(item)
            else:
                normalized[key] = _normalize_body_value(item)
        return MappingProxyType(normalized)
    if isinstance(value, (list, tuple)):
        return tuple(_normalize_body_value(item) for item in value)
    return _freeze_body_scalar(value)


def _thaw_body_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            key: _thaw_body_value(item) for key, item in value.items()
        }
    if isinstance(value, tuple):
        return [_thaw_body_value(item) for item in value]
    return value


def _mask_body_scalar(value: object) -> object:
    if isinstance(value, Mapping):
        return _mask_body_value(value)
    if isinstance(value, tuple):
        return [_mask_body_scalar(item) for item in value]
    return masked_value(value if isinstance(value, str) else str(value))


def _mask_body_value(value: object) -> object:
    if isinstance(value, Mapping):
        masked: dict[str, object] = {}
        for key, item in value.items():
            if is_sensitive_name(key):
                masked[key] = _mask_body_scalar(item)
            else:
                masked[key] = _mask_body_value(item)
        return masked
    if isinstance(value, tuple):
        return [_mask_body_value(item) for item in value]
    return value


def _merge_body_value(
    incoming: object, old: object
) -> object:
    if isinstance(incoming, Mapping):
        previous = old if isinstance(old, Mapping) else {}
        merged: dict[str, object] = {}
        for key, value in incoming.items():
            if is_sensitive_name(key):
                if value is None or is_masked_value(value):
                    if key in previous:
                        merged[key] = previous[key]
                else:
                    merged[key] = _merge_body_value(
                        value, previous.get(key)
                    )
            elif isinstance(value, Mapping):
                merged[key] = _merge_body_value(
                    value, previous.get(key)
                )
            elif isinstance(value, tuple):
                merged[key] = _merge_body_sequence(
                    value, previous.get(key)
                )
            else:
                merged[key] = value
        return MappingProxyType(merged)
    if isinstance(incoming, tuple):
        return _merge_body_sequence(incoming, old)
    return incoming


def _merge_body_sequence(
    incoming: tuple[object, ...], old: object
) -> tuple[object, ...]:
    previous = old if isinstance(old, tuple) else ()
    merged: list[object] = []
    for index, item in enumerate(incoming):
        old_item = previous[index] if index < len(previous) else None
        merged.append(_merge_body_value(item, old_item))
    return tuple(merged)


def _normalize_auth_login_url(value: object, *, required: bool) -> str:
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            'auth profile login_url must be a string'
        )
    text = value.strip()
    if not text:
        if required:
            raise InvalidEnvironmentConfig(
                'auth profile login_url is required'
            )
        return ''
    if any(char.isspace() for char in text):
        raise InvalidEnvironmentConfig(
            'auth profile login_url must not contain whitespace'
        )
    if text.startswith('/'):
        return text
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        raise InvalidEnvironmentConfig(
            'auth profile login_url must be a relative path starting with / '
            'or an absolute http(s) URL'
        )
    return text


def _normalize_auth_method(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            'auth profile method must be one of GET, POST, PUT'
        )
    method = value.strip().upper()
    if method not in _AUTH_LOGIN_METHODS:
        raise InvalidEnvironmentConfig(
            'auth profile method must be one of GET, POST, PUT'
        )
    return method


def _normalize_auth_extract_mode(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            "auth profile extract_mode must be 'json' or 'cookie'"
        )
    mode = value.strip().lower()
    if mode not in _AUTH_EXTRACT_MODES:
        raise InvalidEnvironmentConfig(
            "auth profile extract_mode must be 'json' or 'cookie'"
        )
    return mode


def _normalize_auth_token_path(value: object) -> str:
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            'auth profile token_path must be a string'
        )
    return value.strip()


def _normalize_auth_cookie_name(value: object) -> str:
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            'auth profile cookie_name must be a string'
        )
    return value.strip()


def _validate_token_path(path: str) -> None:
    if not path:
        return
    parts = path.split('.')
    if any(not part or part.strip() != part for part in parts):
        raise InvalidEnvironmentConfig(
            'auth profile token_path must be a dot-separated path'
        )


def _validate_cookie_name(name: str) -> None:
    if not name:
        return
    if name == '*':
        return
    if any(char.isspace() or char in ';=' for char in name):
        raise InvalidEnvironmentConfig(
            'auth profile cookie_name is invalid'
        )


def _normalize_auth_register_mode(value: object) -> str:
    if value is None:
        return 'on_missing'
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            "auth profile register_mode must be 'on_missing' or 'always'"
        )
    mode = value.strip().lower()
    if mode not in _AUTH_REGISTER_MODES:
        raise InvalidEnvironmentConfig(
            "auth profile register_mode must be 'on_missing' or 'always'"
        )
    return mode


def _normalize_hook_auth_role(value: object) -> str:
    if value is None:
        return ''
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            'hook auth_role must be a string'
        )
    role = value.strip()
    if not role or role == '*':
        return role
    if not _AUTH_ROLE_PATTERN.fullmatch(role):
        raise InvalidEnvironmentConfig(
            "hook auth_role must be '*', empty, or match "
            '^[a-z][a-z0-9_]{0,31}$'
        )
    return role


def _normalize_hook_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidEnvironmentConfig(
            'hook url must be a relative path starting with / or an '
            'absolute http:// or https:// URL'
        )
    text = value.strip()
    if any(char.isspace() for char in text):
        raise InvalidEnvironmentConfig(
            'hook url must not contain whitespace'
        )
    if text.startswith('/'):
        return text
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        raise InvalidEnvironmentConfig(
            'hook url must be a relative path starting with / or an '
            'absolute http:// or https:// URL'
        )
    return text


def _normalize_hook_method(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidEnvironmentConfig(
            _hook_method_message()
        )
    method = value.strip().upper()
    if method not in _ALLOWED_HOOK_METHODS:
        raise InvalidEnvironmentConfig(_hook_method_message())
    return method


def _hook_method_message() -> str:
    allowed = ', '.join(sorted(_ALLOWED_HOOK_METHODS))
    return f'hook method must be one of {allowed}'


@dataclass(frozen=True)
class HookConfig:
    '''一条任务级钩子配置。'''

    url: str
    method: str = 'POST'
    headers: Mapping[str, str] = field(default_factory=dict)
    timeout: float = _DEFAULT_HOOK_TIMEOUT
    auth_role: str = ''

    def __post_init__(self) -> None:
        object.__setattr__(self, 'url', _normalize_hook_url(self.url))
        object.__setattr__(
            self, 'method', _normalize_hook_method(self.method)
        )
        if not isinstance(self.headers, Mapping):
            raise InvalidEnvironmentConfig(
                'hook headers must be a mapping of strings'
            )
        object.__setattr__(
            self,
            'headers',
            _normalize_secret_mapping(self.headers, 'hook headers'),
        )
        timeout = self.timeout
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(float(timeout))
            or timeout <= 0
        ):
            raise InvalidEnvironmentConfig(
                'hook timeout must be a positive number'
            )
        object.__setattr__(
            self, 'timeout', min(float(timeout), _MAX_HOOK_TIMEOUT)
        )
        object.__setattr__(
            self, 'auth_role', _normalize_hook_auth_role(self.auth_role)
        )

    @classmethod
    def from_dict(cls, raw: object) -> HookConfig:
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, Mapping):
            raise InvalidEnvironmentConfig('hook must be a mapping')
        headers = raw.get('headers', {})
        if headers is None:
            headers = {}
        return cls(
            url=raw.get('url'),  # type: ignore[arg-type]
            method=raw.get('method', 'POST'),  # type: ignore[arg-type]
            headers=headers,  # type: ignore[arg-type]
            timeout=raw.get('timeout', _DEFAULT_HOOK_TIMEOUT),  # type: ignore[arg-type]
            auth_role=raw.get('auth_role', ''),  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'url': self.url,
            'method': self.method,
            'headers': dict(self.headers),
            'timeout': self.timeout,
        }
        if self.auth_role:
            result['auth_role'] = self.auth_role
        return result

    def masked_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'url': self.url,
            'method': self.method,
            'headers': {
                key: (
                    masked_value(value)
                    if is_sensitive_name(key)
                    else value
                )
                for key, value in self.headers.items()
            },
            'timeout': self.timeout,
        }
        if self.auth_role:
            result['auth_role'] = self.auth_role
        return result

    def merge_secrets(self, old: HookConfig | None) -> HookConfig:
        old_headers = old.headers if isinstance(old, HookConfig) else {}
        headers: dict[str, str] = {}
        for key, value in self.headers.items():
            if is_masked_value(value):
                previous = old_headers.get(key)
                if isinstance(previous, str):
                    headers[key] = previous
            else:
                headers[key] = value
        return HookConfig(
            url=self.url,
            method=self.method,
            headers=headers,
            timeout=self.timeout,
            auth_role=self.auth_role,
        )


@dataclass(frozen=True)
class EnvironmentHooks:
    '''一条环境上的任务级钩子集合。'''

    before_run: HookConfig | None = None
    after_run: HookConfig | None = None

    def __post_init__(self) -> None:
        for name in ('before_run', 'after_run'):
            value = getattr(self, name)
            if value is not None and not isinstance(value, HookConfig):
                raise InvalidEnvironmentConfig(
                    f'{name} must be a HookConfig or None'
                )

    @classmethod
    def from_dict(cls, raw: object) -> EnvironmentHooks:
        if isinstance(raw, cls):
            return raw
        if raw is None:
            return cls()
        if not isinstance(raw, Mapping):
            raise InvalidEnvironmentConfig('environment hooks must be a mapping')
        before = raw.get('before_run')
        after = raw.get('after_run')
        return cls(
            before_run=(
                None if before is None else HookConfig.from_dict(before)
            ),
            after_run=(
                None if after is None else HookConfig.from_dict(after)
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.before_run is not None:
            result['before_run'] = self.before_run.to_dict()
        if self.after_run is not None:
            result['after_run'] = self.after_run.to_dict()
        return result

    def masked_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if self.before_run is not None:
            result['before_run'] = self.before_run.masked_dict()
        if self.after_run is not None:
            result['after_run'] = self.after_run.masked_dict()
        return result

    def merge_secrets(
        self, old: EnvironmentHooks | None
    ) -> EnvironmentHooks:
        previous = old if isinstance(old, EnvironmentHooks) else None
        return EnvironmentHooks(
            before_run=(
                self.before_run.merge_secrets(
                    previous.before_run if previous else None
                )
                if self.before_run is not None
                else None
            ),
            after_run=(
                self.after_run.merge_secrets(
                    previous.after_run if previous else None
                )
                if self.after_run is not None
                else None
            ),
        )


@dataclass(frozen=True)
class AuthProfileConfig:
    '''被测应用的一种角色鉴权配置。'''

    kind: str
    header_name: str = _UNSET  # type: ignore[assignment]
    header_prefix: str = _UNSET  # type: ignore[assignment]
    token: str = ''
    login_url: str = ''
    method: str = 'POST'
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] = field(
        default_factory=lambda: MappingProxyType({})
    )
    extract_mode: str = 'json'
    token_path: str = ''
    cookie_name: str = ''
    timeout_seconds: float = _DEFAULT_AUTH_TIMEOUT
    register_url: str = ''
    register_method: str = 'POST'
    register_headers: Mapping[str, str] = field(default_factory=dict)
    register_body: Mapping[str, Any] = field(
        default_factory=lambda: MappingProxyType({})
    )
    register_mode: str = 'on_missing'

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str):
            raise InvalidEnvironmentConfig(
                "auth profile kind must be 'bearer', 'api_key' or 'http_login'"
            )
        kind = self.kind.strip().lower()
        if kind not in _AUTH_KINDS:
            raise InvalidEnvironmentConfig(
                "auth profile kind must be 'bearer', 'api_key' or 'http_login'"
            )
        object.__setattr__(self, 'kind', kind)
        extract_mode = _normalize_auth_extract_mode(self.extract_mode)
        object.__setattr__(self, 'extract_mode', extract_mode)
        object.__setattr__(
            self, 'method', _normalize_auth_method(self.method)
        )

        header_name = self.header_name
        if header_name is _UNSET or header_name is None:
            header_name = (
                'X-API-Key' if kind == 'api_key' else 'Authorization'
            )
        elif (
            not isinstance(header_name, str)
            or not header_name.strip()
            or any(char.isspace() for char in header_name.strip())
        ):
            raise InvalidEnvironmentConfig(
                'auth profile header_name must be a non-empty header name'
            )
        else:
            header_name = header_name.strip()
        if kind == 'http_login' and extract_mode == 'cookie':
            header_name = 'Cookie'

        header_prefix = self.header_prefix
        if header_prefix is _UNSET or header_prefix is None:
            header_prefix = (
                ''
                if kind == 'api_key'
                or (kind == 'http_login' and extract_mode == 'cookie')
                else 'Bearer '
            )
        elif not isinstance(header_prefix, str):
            raise InvalidEnvironmentConfig(
                'auth profile header_prefix must be a string'
            )
        if kind == 'http_login' and extract_mode == 'cookie':
            header_prefix = ''
        object.__setattr__(self, 'header_name', header_name)
        object.__setattr__(self, 'header_prefix', header_prefix)

        token = self.token
        if token is None or is_masked_value(token):
            token = REDACTED
        if not isinstance(token, str):
            raise InvalidEnvironmentConfig(
                'auth profile token must be a string'
            )
        if kind in ('bearer', 'api_key') and token and not token.strip():
            raise InvalidEnvironmentConfig(
                'auth profile token must not be whitespace-only'
            )
        object.__setattr__(self, 'token', token)

        login_url = _normalize_auth_login_url(
            self.login_url, required=kind == 'http_login'
        )
        object.__setattr__(self, 'login_url', login_url)

        if self.headers is None:
            headers: Mapping[str, str] = {}
        elif not isinstance(self.headers, Mapping):
            raise InvalidEnvironmentConfig(
                'auth profile headers must be a mapping'
            )
        else:
            headers = self.headers
        object.__setattr__(
            self,
            'headers',
            _normalize_secret_mapping(headers, 'auth profile headers'),
        )

        if self.body is None:
            body: object = {}
        else:
            if not isinstance(self.body, Mapping):
                raise InvalidEnvironmentConfig(
                    'auth profile body must be a mapping'
                )
            body = self.body
        object.__setattr__(self, 'body', _normalize_body_value(body))

        token_path = _normalize_auth_token_path(self.token_path)
        _validate_token_path(token_path)
        if kind == 'http_login' and extract_mode == 'json' and not token_path:
            raise InvalidEnvironmentConfig(
                'auth profile token_path is required for json extract_mode'
            )
        object.__setattr__(self, 'token_path', token_path)

        cookie_name = _normalize_auth_cookie_name(self.cookie_name)
        _validate_cookie_name(cookie_name)
        if (
            kind == 'http_login'
            and extract_mode == 'cookie'
            and not cookie_name
        ):
            raise InvalidEnvironmentConfig(
                'auth profile cookie_name is required for cookie extract_mode'
            )
        object.__setattr__(self, 'cookie_name', cookie_name)

        timeout = self.timeout_seconds
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(float(timeout))
            or timeout <= 0
        ):
            raise InvalidEnvironmentConfig(
                'auth profile timeout_seconds must be a positive number'
            )
        object.__setattr__(
            self, 'timeout_seconds', min(float(timeout), _MAX_AUTH_TIMEOUT)
        )

        register_url = _normalize_auth_login_url(
            self.register_url, required=False
        )
        object.__setattr__(self, 'register_url', register_url)
        object.__setattr__(
            self, 'register_method', _normalize_auth_method(self.register_method)
        )
        if self.register_headers is None:
            register_headers: Mapping[str, str] = {}
        elif not isinstance(self.register_headers, Mapping):
            raise InvalidEnvironmentConfig(
                'auth profile register_headers must be a mapping'
            )
        else:
            register_headers = self.register_headers
        object.__setattr__(
            self,
            'register_headers',
            _normalize_secret_mapping(
                register_headers, 'auth profile register_headers'
            ),
        )
        if self.register_body is None:
            register_body: object = {}
        else:
            if not isinstance(self.register_body, Mapping):
                raise InvalidEnvironmentConfig(
                    'auth profile register_body must be a mapping'
                )
            register_body = self.register_body
        object.__setattr__(
            self, 'register_body', _normalize_body_value(register_body)
        )
        object.__setattr__(
            self,
            'register_mode',
            _normalize_auth_register_mode(self.register_mode),
        )

    @classmethod
    def from_dict(cls, raw: object) -> AuthProfileConfig:
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, Mapping):
            raise InvalidEnvironmentConfig(
                'auth profile must be a mapping'
            )
        header_name = raw.get('header_name', _UNSET)
        if header_name is None:
            header_name = _UNSET
        header_prefix = raw.get('header_prefix', _UNSET)
        if header_prefix is None:
            header_prefix = _UNSET
        headers = raw.get('headers', {})
        if headers is None:
            headers = {}
        body = raw.get('body', {})
        if body is None:
            body = {}
        register_headers = raw.get('register_headers', {})
        if register_headers is None:
            register_headers = {}
        register_body = raw.get('register_body', {})
        if register_body is None:
            register_body = {}
        return cls(
            kind=raw.get('kind'),  # type: ignore[arg-type]
            header_name=header_name,  # type: ignore[arg-type]
            header_prefix=header_prefix,  # type: ignore[arg-type]
            token=raw.get('token', ''),  # type: ignore[arg-type]
            login_url=raw.get('login_url', ''),  # type: ignore[arg-type]
            method=raw.get('method', 'POST'),  # type: ignore[arg-type]
            headers=headers,  # type: ignore[arg-type]
            body=body,  # type: ignore[arg-type]
            extract_mode=raw.get('extract_mode', 'json'),  # type: ignore[arg-type]
            token_path=raw.get('token_path', ''),  # type: ignore[arg-type]
            cookie_name=raw.get('cookie_name', ''),  # type: ignore[arg-type]
            timeout_seconds=raw.get('timeout_seconds', _DEFAULT_AUTH_TIMEOUT),  # type: ignore[arg-type]
            register_url=raw.get('register_url', ''),  # type: ignore[arg-type]
            register_method=raw.get('register_method', 'POST'),  # type: ignore[arg-type]
            register_headers=register_headers,  # type: ignore[arg-type]
            register_body=register_body,  # type: ignore[arg-type]
            register_mode=raw.get('register_mode', 'on_missing'),  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'kind': self.kind,
            'header_name': self.header_name,
            'header_prefix': self.header_prefix,
            'token': self.token,
            'login_url': self.login_url,
            'method': self.method,
            'headers': dict(self.headers),
            'body': _thaw_body_value(self.body),
            'extract_mode': self.extract_mode,
            'token_path': self.token_path,
            'cookie_name': self.cookie_name,
            'timeout_seconds': self.timeout_seconds,
        }
        if self.register_url or self.register_headers or self.register_body:
            result['register_url'] = self.register_url
            result['register_method'] = self.register_method
            result['register_headers'] = dict(self.register_headers)
            result['register_body'] = _thaw_body_value(self.register_body)
            result['register_mode'] = self.register_mode
        return result

    def masked_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'kind': self.kind,
            'header_name': self.header_name,
            'header_prefix': self.header_prefix,
            'token': masked_value(self.token),
            'login_url': self.login_url,
            'method': self.method,
            'headers': {
                key: (
                    masked_value(value)
                    if is_sensitive_name(key)
                    else value
                )
                for key, value in self.headers.items()
            },
            'body': _mask_body_value(self.body),
            'extract_mode': self.extract_mode,
            'token_path': self.token_path,
            'cookie_name': self.cookie_name,
            'timeout_seconds': self.timeout_seconds,
        }
        if self.register_url or self.register_headers or self.register_body:
            result['register_url'] = self.register_url
            result['register_method'] = self.register_method
            result['register_headers'] = {
                key: (
                    masked_value(value)
                    if is_sensitive_name(key)
                    else value
                )
                for key, value in self.register_headers.items()
            }
            result['register_body'] = _mask_body_value(self.register_body)
            result['register_mode'] = self.register_mode
        return result

    def merge_secrets(self, old: AuthProfileConfig | None) -> AuthProfileConfig:
        previous = old if isinstance(old, AuthProfileConfig) else None
        token = self.token
        if is_masked_value(token):
            if (
                previous is not None
                and previous.token
                and not is_masked_value(previous.token)
            ):
                token = previous.token
            else:
                # 骨架态：结构已就绪但凭据尚未补填，允许落为空字符串。
                token = ''
        headers = _merge_secret_mapping(
            self.headers, previous.headers if previous else None
        )
        body = _merge_body_value(
            self.body, previous.body if previous else None
        )
        register_headers = _merge_secret_mapping(
            self.register_headers,
            previous.register_headers if previous else None,
        )
        register_body = _merge_body_value(
            self.register_body,
            previous.register_body if previous else None,
        )
        return AuthProfileConfig(
            kind=self.kind,
            header_name=self.header_name,
            header_prefix=self.header_prefix,
            token=token,
            login_url=self.login_url,
            method=self.method,
            headers=headers,
            body=body,  # type: ignore[arg-type]
            extract_mode=self.extract_mode,
            token_path=self.token_path,
            cookie_name=self.cookie_name,
            timeout_seconds=self.timeout_seconds,
            register_url=self.register_url,
            register_method=self.register_method,
            register_headers=register_headers,
            register_body=register_body,  # type: ignore[arg-type]
            register_mode=self.register_mode,
        )


@dataclass(frozen=True)
class EnvironmentConfig:
    '''单条项目环境配置。'''

    id: str
    name: str = ''
    base_url: str = ''
    target_version: str = ''
    variables: Mapping[str, str] = field(default_factory=dict)
    hooks: EnvironmentHooks = field(default_factory=EnvironmentHooks)
    allow_trial: bool = True
    auth_profiles: Mapping[str, AuthProfileConfig] = field(
        default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not valid_env_id(self.id):
            raise InvalidEnvironmentConfig(
                'environment id must match [A-Za-z0-9_.-]{1,64}'
            )
        object.__setattr__(self, 'id', self.id.strip())
        for name in ('name', 'base_url', 'target_version'):
            if not isinstance(getattr(self, name), str):
                raise InvalidEnvironmentConfig(
                    f'environment {name} must be a string'
                )
        if not isinstance(self.variables, Mapping):
            raise InvalidEnvironmentConfig(
                'environment variables must be a mapping of strings'
            )
        object.__setattr__(
            self,
            'variables',
            _normalize_secret_mapping(self.variables, 'environment variables'),
        )
        if self.hooks is None:
            object.__setattr__(self, 'hooks', EnvironmentHooks())
        elif not isinstance(self.hooks, EnvironmentHooks):
            raise InvalidEnvironmentConfig(
                'environment hooks must be an EnvironmentHooks'
            )
        if not isinstance(self.allow_trial, bool):
            raise InvalidEnvironmentConfig(
                'environment allow_trial must be a boolean'
            )
        raw_profiles = self.auth_profiles
        if raw_profiles is None:
            raw_profiles = {}
        if not isinstance(raw_profiles, Mapping):
            raise InvalidEnvironmentConfig(
                'environment auth_profiles must be a mapping'
            )
        profiles: dict[str, AuthProfileConfig] = {}
        for role, profile in raw_profiles.items():
            if not isinstance(role, str) or not _AUTH_ROLE_PATTERN.fullmatch(
                role
            ):
                raise InvalidEnvironmentConfig(
                    'auth profile role name must match '
                    '^[a-z][a-z0-9_]{0,31}$'
                )
            if isinstance(profile, AuthProfileConfig):
                normalized = profile
            elif isinstance(profile, Mapping):
                normalized = AuthProfileConfig.from_dict(profile)
            else:
                raise InvalidEnvironmentConfig(
                    f'auth profile {role!r} must be an AuthProfileConfig'
                )
            profiles[role] = normalized
        object.__setattr__(
            self, 'auth_profiles', MappingProxyType(profiles)
        )
        if self.hooks.before_run is not None and self.hooks.before_run.auth_role:
            raise InvalidEnvironmentConfig(
                'before_run hook cannot specify auth_role because it runs '
                'before auth resolution'
            )
        if self.hooks.after_run is not None:
            role = self.hooks.after_run.auth_role
            if role and role != '*' and role not in profiles:
                raise InvalidEnvironmentConfig(
                    f'after_run hook auth_role {role!r} is not defined in '
                    'auth_profiles'
                )

    @classmethod
    def from_dict(
        cls, raw: object, *, fallback_id: str | None = None
    ) -> EnvironmentConfig:
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, Mapping):
            raise InvalidEnvironmentConfig('environment must be a mapping')
        raw_id = raw.get('id')
        if raw_id is None:
            raw_id = fallback_id
        if raw_id is None:
            raise InvalidEnvironmentConfig('environment id is required')
        if not isinstance(raw_id, str):
            raise InvalidEnvironmentConfig(
                'environment id must match [A-Za-z0-9_.-]{1,64}'
            )
        def text_field(key: str) -> str:
            value = raw.get(key, '')
            if value is None:
                return ''
            if not isinstance(value, str):
                raise InvalidEnvironmentConfig(
                    f'environment {key} must be a string'
                )
            return value

        variables = raw.get('variables', {})
        if variables is None:
            variables = {}
        hooks = raw.get('hooks', {})
        if hooks is None:
            hooks = {}
        auth_profiles = raw.get('auth_profiles', {})
        if auth_profiles is None:
            auth_profiles = {}
        if not isinstance(auth_profiles, Mapping):
            raise InvalidEnvironmentConfig(
                'environment auth_profiles must be a mapping'
            )
        allow_trial = raw.get('allow_trial', True)
        return cls(
            id=raw_id,
            name=text_field('name'),
            base_url=text_field('base_url'),
            target_version=text_field('target_version'),
            variables=variables,  # type: ignore[arg-type]
            hooks=EnvironmentHooks.from_dict(hooks),
            allow_trial=allow_trial,  # type: ignore[arg-type]
            auth_profiles=auth_profiles,  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'name': self.name,
            'base_url': self.base_url,
            'target_version': self.target_version,
            'variables': dict(self.variables),
            'hooks': self.hooks.to_dict(),
            'allow_trial': self.allow_trial,
            'auth_profiles': {
                role: profile.to_dict()
                for role, profile in self.auth_profiles.items()
            },
        }

    def masked_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'name': self.name,
            'base_url': self.base_url,
            'target_version': self.target_version,
            'variables': {
                key: (
                    masked_value(value)
                    if is_sensitive_name(key)
                    else value
                )
                for key, value in self.variables.items()
            },
            'hooks': self.hooks.masked_dict(),
            'allow_trial': self.allow_trial,
            'auth_profiles': {
                role: profile.masked_dict()
                for role, profile in self.auth_profiles.items()
            },
        }

    def merge_secrets(self, old: EnvironmentConfig | None) -> EnvironmentConfig:
        old_variables = old.variables if isinstance(old, EnvironmentConfig) else {}
        variables: dict[str, str] = {}
        for key, value in self.variables.items():
            if is_masked_value(value):
                previous = old_variables.get(key)
                if isinstance(previous, str):
                    variables[key] = previous
            else:
                variables[key] = value
        old_hooks = old.hooks if isinstance(old, EnvironmentConfig) else None
        old_profiles = (
            old.auth_profiles if isinstance(old, EnvironmentConfig) else {}
        )
        profiles = {
            role: profile.merge_secrets(old_profiles.get(role))
            for role, profile in self.auth_profiles.items()
        }
        return EnvironmentConfig(
            id=self.id,
            name=self.name,
            base_url=self.base_url,
            target_version=self.target_version,
            variables=variables,
            hooks=self.hooks.merge_secrets(old_hooks),
            allow_trial=self.allow_trial,
            auth_profiles=profiles,
        )

    def is_runtime_binding(self, name: str) -> bool:
        '''判断一个绑定名是否由平台运行时注入（禁止被用户变量覆盖）。'''

        canonical = canonical_binding_key(name)
        if canonical in _BUILTIN_RUNTIME_BINDINGS:
            return True
        for role in self.auth_profiles:
            prefix = f'STSD_AUTH_{role.upper()}'
            if canonical in (f'{prefix}_HEADERS', f'{prefix}_TOKEN'):
                return True
        return False

    def resolve_bindings(self, names: Sequence[str]) -> dict[str, str]:
        resolved: dict[str, str] = {}
        for name in names:
            if self.is_runtime_binding(name):
                continue
            value = self.base_url if name == 'base_url' else self.variables.get(name)
            if not isinstance(value, str) or not value.strip():
                raise InvalidEnvironmentConfig(
                    f'binding {name!r} is missing from environment {self.id!r}'
                )
            resolved[name] = value
        return resolved


@dataclass(frozen=True)
class ProjectEnvironments:
    '''项目的完整环境集合。'''

    environments: tuple[EnvironmentConfig, ...] = ()
    default_env_id: str = ''

    def __post_init__(self) -> None:
        if not isinstance(self.environments, tuple):
            if isinstance(self.environments, Sequence) and not isinstance(
                self.environments, (str, bytes)
            ):
                object.__setattr__(
                    self, 'environments', tuple(self.environments)
                )
            else:
                raise InvalidEnvironmentConfig(
                    'environments must be a sequence of EnvironmentConfig'
                )
        for env in self.environments:
            if not isinstance(env, EnvironmentConfig):
                raise InvalidEnvironmentConfig(
                    'environments must contain EnvironmentConfig objects'
                )
        ids: set[str] = set()
        for env in self.environments:
            if env.id in ids:
                raise InvalidEnvironmentConfig(
                    f'duplicate environment id {env.id!r}'
                )
            ids.add(env.id)
        if not isinstance(self.default_env_id, str):
            raise InvalidEnvironmentConfig('default_env_id must be a string')
        if not self.environments:
            if self.default_env_id:
                object.__setattr__(self, 'default_env_id', '')
        elif self.default_env_id not in ids:
            object.__setattr__(
                self, 'default_env_id', self.environments[0].id
            )

    @classmethod
    def from_dict(
        cls, raw: object, *, strict: bool = True
    ) -> ProjectEnvironments:
        if isinstance(raw, cls):
            return raw
        if raw is None:
            if strict:
                raise InvalidEnvironmentConfig('web_config must be an object')
            return cls()
        if not isinstance(raw, Mapping):
            if strict:
                raise InvalidEnvironmentConfig('web_config must be an object')
            return cls()
        if not raw:
            return cls()
        if 'environments' not in raw:
            if strict:
                raise InvalidEnvironmentConfig(
                    "web_config must be multi-environment format with an "
                    "'environments' list"
                )
            return cls()
        raw_environments = raw.get('environments')
        if isinstance(raw_environments, (str, bytes)) or not isinstance(
            raw_environments, Sequence
        ):
            if strict:
                raise InvalidEnvironmentConfig(
                    "web_config 'environments' must be a list"
                )
            return cls()
        parsed: list[EnvironmentConfig] = []
        seen: set[str] = set()
        for item in raw_environments:
            try:
                env = EnvironmentConfig.from_dict(item)
            except InvalidEnvironmentConfig:
                if strict:
                    raise
                continue
            if env.id in seen:
                if strict:
                    raise InvalidEnvironmentConfig(
                        f'duplicate environment id {env.id!r}'
                    )
                continue
            seen.add(env.id)
            parsed.append(env)
        default_id = raw.get('default_env_id', '')
        if default_id is None:
            default_id = ''
        if not isinstance(default_id, str):
            if strict:
                raise InvalidEnvironmentConfig(
                    'default_env_id must be a string'
                )
            default_id = ''
        return cls(
            environments=tuple(parsed),
            default_env_id=default_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            'environments': [env.to_dict() for env in self.environments],
            'default_env_id': self.default_env_id,
        }

    def masked_dict(self) -> dict[str, Any]:
        return {
            'environments': [
                env.masked_dict() for env in self.environments
            ],
            'default_env_id': self.default_env_id,
        }

    def get(self, env_id: str) -> EnvironmentConfig | None:
        for env in self.environments:
            if env.id == env_id:
                return env
        return None

    def default(self) -> EnvironmentConfig | None:
        return self.get(self.default_env_id) if self.default_env_id else None

    def resolve(self, env_id: str | None = None) -> EnvironmentConfig | None:
        if env_id is None:
            return self.default()
        return self.get(env_id)

    def add(
        self, env: EnvironmentConfig, *, set_default: bool = False
    ) -> ProjectEnvironments:
        if not isinstance(env, EnvironmentConfig):
            raise InvalidEnvironmentConfig(
                'environment must be an EnvironmentConfig'
            )
        if self.get(env.id) is not None:
            raise InvalidEnvironmentConfig(
                f'duplicate environment id {env.id!r}'
            )
        return ProjectEnvironments(
            environments=(*self.environments, env),
            default_env_id=env.id if set_default else self.default_env_id,
        )

    def update(
        self,
        env_id: str,
        incoming: EnvironmentConfig,
        *,
        set_default: bool = False,
    ) -> ProjectEnvironments:
        if not isinstance(incoming, EnvironmentConfig):
            raise InvalidEnvironmentConfig(
                'environment must be an EnvironmentConfig'
            )
        if incoming.id != env_id:
            raise InvalidEnvironmentConfig(
                f'environment id {incoming.id!r} does not match {env_id!r}'
            )
        old = self.get(env_id)
        if old is None:
            raise InvalidEnvironmentConfig(
                f'environment {env_id!r} not found'
            )
        merged = incoming.merge_secrets(old)
        return ProjectEnvironments(
            environments=tuple(
                merged if env.id == env_id else env
                for env in self.environments
            ),
            default_env_id=env_id if set_default else self.default_env_id,
        )

    def remove(self, env_id: str) -> ProjectEnvironments:
        if self.get(env_id) is None:
            raise InvalidEnvironmentConfig(
                f'environment {env_id!r} not found'
            )
        remaining = tuple(
            env for env in self.environments if env.id != env_id
        )
        default_id = (
            self.default_env_id
            if self.default_env_id != env_id
            else (remaining[0].id if remaining else '')
        )
        return ProjectEnvironments(
            environments=remaining,
            default_env_id=default_id,
        )

    def merge_secrets(self, old: ProjectEnvironments) -> ProjectEnvironments:
        previous = old if isinstance(old, ProjectEnvironments) else None
        old_by_id = (
            {env.id: env for env in previous.environments}
            if previous is not None
            else {}
        )
        return ProjectEnvironments(
            environments=tuple(
                env.merge_secrets(old_by_id.get(env.id))
                for env in self.environments
            ),
            default_env_id=self.default_env_id,
        )
