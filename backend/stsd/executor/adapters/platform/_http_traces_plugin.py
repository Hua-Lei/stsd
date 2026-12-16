"""极薄 HTTP 留证插件（纯标准库）。

由 ``PytestPlatform`` 写进工作目录后用 ``-p _stsd_http_traces`` 加载：
只在已安装 ``httpx`` / ``requests`` 时包装它们的 send 方法，把每次请求和
响应的脱敏副本记下来，会话结束时写 ``_stsd_traces.json``。
"""

from __future__ import annotations

import contextvars
import json
import time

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
_SENSITIVE_PARTS = ('token', 'secret', 'password')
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
# 记录
# ---------------------------------------------------------------------------
def _remember(request, response, started, error):
    if len(_TRACES) >= MAX_TRACES:
        return
    request_headers = getattr(request, 'headers', None) or {}
    body = _request_body(request)
    trace = {
        'check_name': _CURRENT.get(),
        'phase': _PHASE.get(),
        'method': str(getattr(request, 'method', '')).upper(),
        'url': str(getattr(request, 'url', '')),
        'request_headers': _headers(request_headers),
        'request_body': _text(body, request_headers.get('content-type', '')),
        'status_code': None,
        'response_headers': {},
        'response_body': '',
        'duration_ms': round((time.perf_counter() - started) * 1000, 1),
        'error': '',
    }
    if response is not None:
        response_headers = getattr(response, 'headers', None) or {}
        trace['status_code'] = getattr(response, 'status_code', None)
        trace['response_headers'] = _headers(response_headers)
        trace['response_body'] = _text(
            _response_body(response), response_headers.get('content-type', '')
        )
    elif error is not None:
        trace['error'] = (
            f'{type(error).__name__}: {error}'
        )[:MAX_ERROR_CHARS]
    _TRACES.append(trace)


def _headers(headers):
    recorded = {}
    for key, value in headers.items():
        lowered = str(key).lower()
        sensitive = lowered in _SENSITIVE_HEADERS or any(
            part in lowered for part in _SENSITIVE_PARTS
        )
        recorded[str(key)] = REDACTED if sensitive else str(value)
    return recorded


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


def _text(payload, content_type):
    if payload is None or payload == b'' or payload == '':
        return ''
    if isinstance(payload, str):
        return _truncate(payload)
    data = bytes(payload)
    lowered = str(content_type or '').lower()
    if lowered and not any(marker in lowered for marker in _TEXTUAL_TYPES):
        return f'<binary {len(data)} bytes>'
    try:
        return _truncate(data.decode('utf-8'))
    except UnicodeDecodeError:
        return f'<binary {len(data)} bytes>'


def _truncate(text):
    if len(text) <= MAX_BODY_CHARS:
        return text
    return text[:MAX_BODY_CHARS] + '...[truncated]'
