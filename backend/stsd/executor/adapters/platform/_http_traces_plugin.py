"""极薄 HTTP 留证插件（纯标准库）。

由 ``PytestPlatform`` 写进工作目录后用 ``-p _stsd_http_traces`` 加载：
只在已安装 ``httpx`` / ``requests`` 时包装它们的 send 方法，把每次请求和
响应的脱敏副本记下来，会话结束时写 ``_stsd_traces.json``。
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import time
from urllib.parse import parse_qsl, quote_plus, urlsplit, urlunsplit

TRACE_FILE = '_stsd_traces.json'
MAX_TRACES = 100
MAX_BODY_CHARS = 8192
MAX_ERROR_CHARS = 4000
REDACTED = '***REDACTED***'

_SENSITIVE_HEADERS = frozenset(
    {
        'authorization',
        'cookie',
        'set-cookie',
        'x-api-key',
        'proxy-authorization',
    }
)
_SENSITIVE_NAMES = frozenset(
    {
        'token',
        'access_token',
        'refresh_token',
        'id_token',
        'api_key',
        'apikey',
        'secret',
        'password',
        'key',
        'sig',
        'signature',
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
    'signature',
)
_TEXTUAL_TYPES = (
    'text/',
    'application/json',
    'application/xml',
    'application/javascript',
    'application/x-www-form-urlencoded',
    'application/graphql',
)

_TRACES = []
_CURRENT = contextvars.ContextVar('stsd_check_name', default='')
_PHASE = contextvars.ContextVar('stsd_phase', default='')


def pytest_sessionstart(session):
    _install_httpx()
    _install_requests()


def pytest_runtest_setup(item):
    _CURRENT.set(item.name)
    _PHASE.set('setup')


def pytest_runtest_call(item):
    _CURRENT.set(item.name)
    _PHASE.set('call')


def pytest_runtest_teardown(item, nextitem):
    _CURRENT.set(item.name)
    _PHASE.set('teardown')


def pytest_runtest_logfinish(nodeid, location):
    _CURRENT.set('')
    _PHASE.set('')


def pytest_sessionfinish(session, exitstatus):
    try:
        with open(TRACE_FILE, 'w', encoding='utf-8') as handle:
            json.dump(_TRACES, handle, ensure_ascii=False)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 包装
# ---------------------------------------------------------------------------
def _install_httpx():
    try:
        import httpx
    except Exception:  # noqa: BLE001 - 插件不能影响被测代码
        return
    if getattr(httpx.Client.send, '_stsd_traced', False):
        return

    original = httpx.Client.send

    def traced(self, request, *args, **kwargs):
        started = time.perf_counter()
        try:
            response = original(self, request, *args, **kwargs)
        except Exception as exc:
            _remember(request, None, started, exc)
            raise
        _remember(request, response, started, None)
        return response

    traced._stsd_traced = True
    httpx.Client.send = traced

    async_original = httpx.AsyncClient.send

    async def async_traced(self, request, *args, **kwargs):
        started = time.perf_counter()
        try:
            response = await async_original(self, request, *args, **kwargs)
        except Exception as exc:
            _remember(request, None, started, exc)
            raise
        _remember(request, response, started, None)
        return response

    async_traced._stsd_traced = True
    httpx.AsyncClient.send = async_traced


def _install_requests():
    try:
        import requests
    except Exception:  # noqa: BLE001 - 插件不能影响被测代码
        return
    if getattr(requests.Session.send, '_stsd_traced', False):
        return

    original = requests.Session.send

    def traced(self, request, **kwargs):
        started = time.perf_counter()
        try:
            response = original(self, request, **kwargs)
        except Exception as exc:
            _remember(request, None, started, exc)
            raise
        _remember(request, response, started, None)
        return response

    traced._stsd_traced = True
    requests.Session.send = traced


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------
def _is_sensitive_name(name):
    lowered = str(name).strip().lower()
    if lowered in _SENSITIVE_HEADERS or lowered in _SENSITIVE_NAMES:
        return True
    if any(part in lowered for part in _SENSITIVE_PARTS):
        return True
    segments = [part for part in re.split(r'[^a-z0-9]+', lowered) if part]
    return 'key' in segments or 'apikey' in segments or 'sig' in segments


def _dynamic_secrets():
    values = set()
    for key, value in os.environ.items():
        upper = key.upper()
        if not (
            upper.startswith('STSD_AUTH_') and upper.endswith('_TOKEN')
        ):
            continue
        cleaned = value.strip()
        if len(cleaned) >= 6 and cleaned != REDACTED:
            values.add(cleaned)
    return tuple(sorted(values, key=len, reverse=True))


def _redact_dynamic(text, secrets):
    for secret in secrets:
        if secret in text:
            text = text.replace(secret, REDACTED)
    return text


def _redact_url(url, secrets=()):
    try:
        parts = urlsplit(url)
    except ValueError:
        return _redact_dynamic(url, secrets)
    query = parts.query
    if query:
        pairs = parse_qsl(query, keep_blank_values=True)
        rendered = []
        for key, value in pairs:
            if _is_sensitive_name(key):
                value = REDACTED
            else:
                value = _redact_dynamic(value, secrets)
            rendered.append(
                f'{quote_plus(key)}={quote_plus(value, safe="*")}'
            )
        query = '&'.join(rendered)
    rebuilt = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, query, parts.fragment)
    )
    return _redact_dynamic(rebuilt, secrets)


def _headers(headers, secrets=()):
    recorded = {}
    for key, value in headers.items():
        if _is_sensitive_name(key):
            recorded[str(key)] = REDACTED
        else:
            recorded[str(key)] = _redact_dynamic(str(value), secrets)
    return recorded


def _redact_json_value(value, secrets):
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            if _is_sensitive_name(key) and not isinstance(
                item, (dict, list)
            ):
                redacted[key] = REDACTED
            elif isinstance(item, (dict, list)):
                redacted[key] = _redact_json_value(item, secrets)
            elif isinstance(item, str):
                redacted[key] = _redact_dynamic(item, secrets)
            else:
                redacted[key] = item
        return redacted
    if isinstance(value, list):
        return [_redact_json_value(item, secrets) for item in value]
    if isinstance(value, str):
        return _redact_dynamic(value, secrets)
    return value


def _redact_body_text(text, content_type, secrets=()):
    lowered = str(content_type or '').lower()
    stripped = text.lstrip()
    looks_json = 'json' in lowered or stripped.startswith(('{', '['))
    if looks_json:
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            pass
        else:
            redacted = _redact_json_value(parsed, secrets)
            try:
                return json.dumps(redacted, ensure_ascii=False)
            except (TypeError, ValueError):
                pass
    return _redact_dynamic(text, secrets)


def _content_type(headers):
    for key, value in headers.items():
        if str(key).lower() == 'content-type':
            return str(value)
    return ''


# ---------------------------------------------------------------------------
# 记录
# ---------------------------------------------------------------------------
def _remember(request, response, started, error):
    if len(_TRACES) >= MAX_TRACES:
        return
    secrets = _dynamic_secrets()
    request_headers_raw = getattr(request, 'headers', None) or {}
    body = _request_body(request)
    trace = {
        'check_name': _CURRENT.get(),
        'phase': _PHASE.get(),
        'method': str(getattr(request, 'method', '')).upper(),
        'url': _redact_url(str(getattr(request, 'url', '')), secrets),
        'request_headers': _headers(request_headers_raw, secrets),
        'request_body': _text(
            body, _content_type(request_headers_raw), secrets
        ),
        'status_code': None,
        'response_headers': {},
        'response_body': '',
        'duration_ms': round((time.perf_counter() - started) * 1000, 1),
        'error': '',
    }
    if response is not None:
        response_headers_raw = getattr(response, 'headers', None) or {}
        trace['status_code'] = getattr(response, 'status_code', None)
        trace['response_headers'] = _headers(
            response_headers_raw, secrets
        )
        trace['response_body'] = _text(
            _response_body(response),
            _content_type(response_headers_raw),
            secrets,
        )
    elif error is not None:
        trace['error'] = _redact_dynamic(
            f'{type(error).__name__}: {error}', secrets
        )[:MAX_ERROR_CHARS]
    _TRACES.append(trace)


def _request_body(request):
    try:
        body = getattr(request, 'content', None)
    except Exception:  # noqa: BLE001 - 流式请求可能没有可读 body
        body = None
    if body is None:
        try:
            body = getattr(request, 'body', None)
        except Exception:  # noqa: BLE001 - 同上
            body = None
    return body


def _response_body(response):
    try:
        return response.content
    except Exception:  # noqa: BLE001 - 流式响应读不到正文
        return None


def _text(payload, content_type, secrets=()):
    if payload is None or payload == b'' or payload == '':
        return ''
    if isinstance(payload, str):
        text = payload
    else:
        data = bytes(payload)
        lowered = str(content_type or '').lower()
        if lowered and not any(marker in lowered for marker in _TEXTUAL_TYPES):
            return f'<binary {len(data)} bytes>'
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            return f'<binary {len(data)} bytes>'
    return _truncate(_redact_body_text(text, content_type, secrets))


def _truncate(text):
    if len(text) <= MAX_BODY_CHARS:
        return text
    return text[:MAX_BODY_CHARS] + '...[truncated]'
