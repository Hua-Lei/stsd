"""执行结果与留证值对象。

执行器交付、结果系统落库与 Agent 读取共用这些形状；JSON 编解码跟着
值对象走，事件总线与事件载荷留在 ``stsd.shared.events``。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

RevisionStatus = Literal['passed', 'failed', 'error', 'not_run']
CheckStatus = Literal['passed', 'failed', 'error', 'skipped']
HttpPhase = Literal['', 'setup', 'call', 'teardown']
HttpOutcome = Literal[
    'business_success',
    'business_rejected',
    'timeout',
    'connection_error',
    'unknown',
]
OutcomeKind = Literal[
    'business_success',
    'business_rejected',
    'timeout',
    'connection_error',
    'assertion_failed',
    'execution_error',
    'not_run',
]

HTTP_PHASES: frozenset[str] = frozenset({'', 'setup', 'call', 'teardown'})
HTTP_OUTCOMES: frozenset[str] = frozenset(
    {
        'business_success',
        'business_rejected',
        'timeout',
        'connection_error',
        'unknown',
    }
)
OUTCOME_KINDS: frozenset[str] = frozenset(
    {
        'business_success',
        'business_rejected',
        'timeout',
        'connection_error',
        'assertion_failed',
        'execution_error',
        'not_run',
    }
)

_TIMEOUT_RE = re.compile(
    r'\b('
    r'readtimeout|connecttimeout|writetimeout|pooltimeout|'
    r'timeoutexception|timeouterror|timeoutexpired|'
    r'timed\s+out|pytest\s+timed\s+out|request\s+timeout|'
    r'gateway\s+timeout'
    r')\b',
    re.IGNORECASE,
)
_CONNECTION_RE = re.compile(
    r'\b('
    r'connecterror|connectionerror|connectionrefusederror|'
    r'connectionreseterror|connectionabortederror|brokenpipeerror|'
    r'newconnectionerror|nameresolutionerror|remoteprotocolerror|'
    r'proxyerror|sslerror|networkerror|maxretryerror|gaierror|'
    r'connection\s+refused|connection\s+reset|failed\s+to\s+establish|'
    r'name\s+or\s+service\s+not\s+known|nodename\s+nor\s+servname|'
    r'temporary\s+failure\s+in\s+name\s+resolution|no\s+route\s+to\s+host|'
    r'cannot\s+assign\s+requested\s+address|unreachable'
    r')\b',
    re.IGNORECASE,
)


_SUCCESS_CODE_VALUES: frozenset[object] = frozenset(
    {0, 200, 201, 204, '0', '200', '201', '204', 'ok', 'success'}
)
_ERROR_DETAIL_KEYS: tuple[str, ...] = (
    'error_message',
    'errmsg',
    'err_msg',
    'error',
    'error_code',
    'err_code',
)
_OUTCOME_REASON_LIMIT = 240


def _parse_json_dict(response_body: str) -> dict[str, Any] | None:
    stripped = (response_body or '').lstrip()
    if not stripped.startswith('{'):
        return None
    try:
        parsed = json.loads(stripped)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _is_non_success_code(code: object) -> bool:
    if code is None or isinstance(code, bool):
        return False
    if isinstance(code, int):
        return code not in (0, 200, 201, 204)
    if isinstance(code, str):
        cleaned = code.strip()
        if not cleaned:
            return False
        return cleaned.lower() not in {
            str(item).lower() for item in _SUCCESS_CODE_VALUES
        }
    return False


def _is_json_business_rejection(response_body: str) -> bool:
    data = _parse_json_dict(response_body)
    if data is None:
        return False
    if data.get('ok') is False or data.get('success') is False:
        return True
    if _is_non_success_code(data.get('code')):
        for key in _ERROR_DETAIL_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return True
            if value is not None and not isinstance(value, (bool, str)):
                return True
    return False


def _extract_json_rejection_detail(response_body: str) -> str:
    data = _parse_json_dict(response_body)
    if data is None:
        return ''
    parts: list[str] = []
    if data.get('ok') is False:
        parts.append('ok=false')
    elif data.get('success') is False:
        parts.append('success=false')
    elif _is_non_success_code(data.get('code')):
        parts.append(f'code={data.get("code")}')
    for key in (
        'message',
        'msg',
        'error_message',
        'errmsg',
        'err_msg',
        'error',
        'detail',
    ):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
            break
    joined = ', '.join(parts)
    if len(joined) > 80:
        return joined[:77] + '...'
    return joined


def classify_http_trace(
    status_code: int | None,
    error: str = '',
    response_body: str = '',
) -> HttpOutcome:
    """将单次 HTTP 交互归类为业务成功、业务拒绝、超时或连接失败。"""

    err = (error or '').strip()
    if err:
        if _TIMEOUT_RE.search(err) or 'timeout' in err.lower():
            return 'timeout'
        if _CONNECTION_RE.search(err):
            return 'connection_error'
        if status_code is None:
            return 'connection_error'
    if status_code is not None:
        if status_code == 504:
            return 'timeout'
        if status_code in (502, 503):
            return 'connection_error'
        if status_code >= 400:
            return 'business_rejected'
        if 200 <= status_code < 300:
            if _is_json_business_rejection(response_body):
                return 'business_rejected'
            return 'business_success'
        if 300 <= status_code < 400:
            return 'business_success'
    return 'unknown'


def _effective_trace_outcome(trace: HttpTrace) -> HttpOutcome:
    if trace.outcome != 'unknown':
        return trace.outcome
    return classify_http_trace(
        trace.status_code, trace.error, trace.response_body
    )


def _prioritize_traces(traces: Sequence[HttpTrace]) -> list[HttpTrace]:
    """优先取 call 阶段请求，避免 setup/teardown 干扰业务语义。"""

    call_traces = [trace for trace in traces if trace.phase == 'call']
    if call_traces:
        return call_traces
    non_teardown = [
        trace
        for trace in traces
        if trace.check_name and trace.phase != 'teardown'
    ]
    if non_teardown:
        return non_teardown
    return list(traces)


def classify_revision_outcome(
    status: str,
    *,
    output: str = '',
    checks: Sequence[CheckResult] = (),
    http_traces: Sequence[HttpTrace] = (),
    timed_out: bool = False,
) -> OutcomeKind:
    """结合修订执行结论、检查项、原始输出与 HTTP 留证做结构化归类。"""

    if status == 'not_run':
        return 'not_run'
    if timed_out:
        return 'timeout'

    all_outcomes = [_effective_trace_outcome(trace) for trace in http_traces]
    prioritized = _prioritize_traces(http_traces)
    prioritized_outcomes = [
        _effective_trace_outcome(trace) for trace in prioritized
    ]

    if status in ('failed', 'error'):
        if 'timeout' in all_outcomes:
            return 'timeout'
        if 'connection_error' in all_outcomes:
            return 'connection_error'
        combined_text = '\n'.join(
            part
            for part in (
                output,
                *(check.message for check in checks if check.message),
            )
            if part
        )
        if combined_text:
            if _TIMEOUT_RE.search(combined_text):
                return 'timeout'
            if _CONNECTION_RE.search(combined_text):
                return 'connection_error'
        if 'business_rejected' in prioritized_outcomes or (
            'business_rejected' in all_outcomes
        ):
            return 'business_rejected'
        return 'assertion_failed' if status == 'failed' else 'execution_error'

    if prioritized_outcomes:
        known = [item for item in prioritized_outcomes if item != 'unknown']
        if known and known[-1] == 'business_rejected':
            return 'business_rejected'
    return 'business_success'


def _short_url(url: str) -> str:
    text = (url or '').strip()
    if not text:
        return ''
    try:
        parsed = urlsplit(text)
    except ValueError:
        return text[:80]
    path = parsed.path or '/'
    if parsed.query:
        query = (
            parsed.query
            if len(parsed.query) <= 32
            else parsed.query[:29] + '...'
        )
        return f'{path}?{query}'
    return path


def _pick_trace_for_kind(
    traces: Sequence[HttpTrace], target_outcome: HttpOutcome
) -> HttpTrace | None:
    for group in (
        [trace for trace in traces if trace.phase == 'call'],
        [trace for trace in traces if trace.phase != 'teardown'],
        list(traces),
    ):
        matched = [
            trace
            for trace in group
            if _effective_trace_outcome(trace) == target_outcome
        ]
        if matched:
            return matched[-1]
    return None


def _first_meaningful_line(text: str, *, pattern: re.Pattern[str] | None = None) -> str:
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    if pattern is not None:
        for line in lines:
            if pattern.search(line):
                return line[:160]
    for line in lines:
        if line.startswith(('E   ', 'AssertionError', 'FAILED', 'ERROR')):
            return line.removeprefix('E   ').strip()[:160]
    for line in lines:
        if not line.startswith(('=', '-', '_')):
            return line[:160]
    return ''


def _limit_reason(reason: str) -> str:
    cleaned = ' '.join((reason or '').split())
    if len(cleaned) <= _OUTCOME_REASON_LIMIT:
        return cleaned
    return cleaned[: _OUTCOME_REASON_LIMIT - 3] + '...'


def summarize_outcome_reason(
    outcome_kind: str,
    *,
    status: str,
    output: str = '',
    checks: Sequence[CheckResult] = (),
    http_traces: Sequence[HttpTrace] = (),
) -> str:
    """提炼决定结构化分类的一句话触发原因，便于在结果和故障分析中定位。"""

    if outcome_kind == 'timeout':
        trace = _pick_trace_for_kind(http_traces, 'timeout')
        if trace is not None:
            endpoint = f'{trace.method} {_short_url(trace.url)}'.strip()
            detail = trace.error or (
                f'HTTP {trace.status_code}' if trace.status_code else '请求超时'
            )
            return _limit_reason(
                f'{endpoint} 请求超时（{detail}，{trace.duration_ms:.1f} ms）'
            )
        line = _first_meaningful_line(output, pattern=_TIMEOUT_RE)
        return _limit_reason(f'测试执行超时：{line}' if line else '测试执行超时')

    if outcome_kind == 'connection_error':
        trace = _pick_trace_for_kind(http_traces, 'connection_error')
        if trace is not None:
            endpoint = f'{trace.method} {_short_url(trace.url)}'.strip()
            detail = trace.error or (
                f'HTTP {trace.status_code}' if trace.status_code else '连接异常'
            )
            return _limit_reason(f'{endpoint} 连接失败（{detail}）')
        combined = '\n'.join(
            part
            for part in (output, *(c.message for c in checks if c.message))
            if part
        )
        line = _first_meaningful_line(combined, pattern=_CONNECTION_RE)
        return _limit_reason(f'连接失败：{line}' if line else '目标服务连接失败')

    if outcome_kind == 'business_rejected':
        trace = _pick_trace_for_kind(http_traces, 'business_rejected')
        if trace is not None:
            endpoint = f'{trace.method} {_short_url(trace.url)}'.strip()
            if trace.status_code is not None and trace.status_code < 300:
                detail = _extract_json_rejection_detail(trace.response_body)
                extra = f'，{detail}' if detail else ''
                return _limit_reason(
                    f'{endpoint} 业务拒绝（HTTP {trace.status_code}{extra}）'
                )
            return _limit_reason(f'{endpoint} 返回 HTTP {trace.status_code}')
        return '目标接口返回业务拒绝'

    if outcome_kind == 'business_success':
        trace = _pick_trace_for_kind(http_traces, 'business_success')
        if trace is not None and trace.status_code is not None:
            endpoint = f'{trace.method} {_short_url(trace.url)}'.strip()
            return _limit_reason(f'{endpoint} 返回 HTTP {trace.status_code}')
        return '测试检查全部通过'

    if outcome_kind == 'assertion_failed':
        for check in checks:
            if check.status in ('failed', 'error'):
                line = _first_meaningful_line(check.message)
                return _limit_reason(
                    f'{check.name}: {line}' if line else f'{check.name} 断言失败'
                )
        line = _first_meaningful_line(output)
        return _limit_reason(line or '断言校验未通过')

    if outcome_kind == 'execution_error':
        line = _first_meaningful_line(output)
        return _limit_reason(line or '用例执行出错')

    if outcome_kind == 'not_run' or status == 'not_run':
        line = _first_meaningful_line(output)
        return _limit_reason(line or '环境或前置配置未就绪，未运行')

    return ''


@dataclass(frozen=True)
class CheckResult:
    """平台无关的子检查项明细（pytest 用例、断言项、k6 check 等）。"""

    name: str
    status: CheckStatus
    duration_ms: float = 0.0
    message: str = ''  # 失败/错误摘要与堆栈尾部（上限 4000 字符）

    def to_dict(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'status': self.status,
            'duration_ms': self.duration_ms,
            'message': self.message,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CheckResult:
        return cls(
            name=data['name'],
            status=data['status'],
            duration_ms=float(data.get('duration_ms', 0.0)),
            message=data.get('message', ''),
        )


@dataclass(frozen=True)
class HttpTrace:
    """单次 HTTP 交互现场证据（已脱敏、已限长）。"""

    check_name: str  # 归属子检查项名；模块级/setup 可为空串
    method: str
    url: str
    request_headers: Mapping[str, str]
    request_body: str
    status_code: int | None
    response_headers: Mapping[str, str]
    response_body: str
    duration_ms: float = 0.0
    error: str = ''
    outcome: HttpOutcome = 'unknown'
    phase: HttpPhase = ''

    def __post_init__(self) -> None:
        if self.phase not in HTTP_PHASES:
            object.__setattr__(self, 'phase', '')
        if self.outcome not in HTTP_OUTCOMES or (
            self.outcome == 'unknown'
            and (self.status_code is not None or bool(self.error.strip()))
        ):
            object.__setattr__(
                self,
                'outcome',
                classify_http_trace(
                    self.status_code, self.error, self.response_body
                ),
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            'check_name': self.check_name,
            'phase': self.phase,
            'method': self.method,
            'url': self.url,
            'request_headers': dict(self.request_headers),
            'request_body': self.request_body,
            'status_code': self.status_code,
            'response_headers': dict(self.response_headers),
            'response_body': self.response_body,
            'duration_ms': self.duration_ms,
            'error': self.error,
            'outcome': self.outcome,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HttpTrace:
        return cls(
            check_name=data.get('check_name', ''),
            method=data['method'],
            url=data['url'],
            request_headers=dict(data.get('request_headers', {})),
            request_body=data.get('request_body', ''),
            status_code=data.get('status_code'),
            response_headers=dict(data.get('response_headers', {})),
            response_body=data.get('response_body', ''),
            duration_ms=float(data.get('duration_ms', 0.0)),
            error=data.get('error', ''),
            outcome=data.get('outcome', 'unknown'),
            phase=data.get('phase', ''),
        )


@dataclass(frozen=True)
class PerformanceMetrics:
    """性能测试聚合指标快照（例如 k6 summary-export）。"""

    tool: str = 'k6'
    requests_total: int = 0
    rps: float = 0.0
    error_rate: float = 0.0
    failed_requests: int = 0
    avg_ms: float = 0.0
    min_ms: float = 0.0
    med_ms: float = 0.0
    p90_ms: float = 0.0
    p95_ms: float = 0.0
    p99_ms: float = 0.0
    max_ms: float = 0.0
    vus_max: int = 0
    iterations: int = 0
    data_received_bytes: int = 0
    data_sent_bytes: int = 0
    checks_passed: int = 0
    checks_failed: int = 0
    thresholds_total: int = 0
    thresholds_failed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            'tool': self.tool,
            'requests_total': self.requests_total,
            'rps': self.rps,
            'error_rate': self.error_rate,
            'failed_requests': self.failed_requests,
            'avg_ms': self.avg_ms,
            'min_ms': self.min_ms,
            'med_ms': self.med_ms,
            'p90_ms': self.p90_ms,
            'p95_ms': self.p95_ms,
            'p99_ms': self.p99_ms,
            'max_ms': self.max_ms,
            'vus_max': self.vus_max,
            'iterations': self.iterations,
            'data_received_bytes': self.data_received_bytes,
            'data_sent_bytes': self.data_sent_bytes,
            'checks_passed': self.checks_passed,
            'checks_failed': self.checks_failed,
            'thresholds_total': self.thresholds_total,
            'thresholds_failed': self.thresholds_failed,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PerformanceMetrics:
        return cls(
            tool=str(data.get('tool', 'k6')),
            requests_total=int(data.get('requests_total', 0)),
            rps=float(data.get('rps', 0.0)),
            error_rate=float(data.get('error_rate', 0.0)),
            failed_requests=int(data.get('failed_requests', 0)),
            avg_ms=float(data.get('avg_ms', 0.0)),
            min_ms=float(data.get('min_ms', 0.0)),
            med_ms=float(data.get('med_ms', 0.0)),
            p90_ms=float(data.get('p90_ms', 0.0)),
            p95_ms=float(data.get('p95_ms', 0.0)),
            p99_ms=float(data.get('p99_ms', 0.0)),
            max_ms=float(data.get('max_ms', 0.0)),
            vus_max=int(data.get('vus_max', 0)),
            iterations=int(data.get('iterations', 0)),
            data_received_bytes=int(data.get('data_received_bytes', 0)),
            data_sent_bytes=int(data.get('data_sent_bytes', 0)),
            checks_passed=int(data.get('checks_passed', 0)),
            checks_failed=int(data.get('checks_failed', 0)),
            thresholds_total=int(data.get('thresholds_total', 0)),
            thresholds_failed=int(data.get('thresholds_failed', 0)),
        )


@dataclass(frozen=True)
class RevisionResult:
    """一次任务里某条修订的结果。

    ``output`` 是平台进程的原始输出，``not_run`` 时是没跑起来的原因。
    执行器不解析它，结果系统原样保存和展示；``checks``、``http_traces``
    与 ``perf_metrics`` 是平台适配器按需交付的结构化留证。
    """

    testpoint_id: str
    revision_ver: int
    status: RevisionStatus
    output: str
    duration_ms: float = 0.0
    checks: tuple[CheckResult, ...] = ()
    http_traces: tuple[HttpTrace, ...] = ()
    outcome_kind: OutcomeKind | None = None
    outcome_reason: str = ''
    perf_metrics: PerformanceMetrics | None = None

    def __post_init__(self) -> None:
        resolved_kind = self.outcome_kind
        if resolved_kind not in OUTCOME_KINDS:
            resolved_kind = classify_revision_outcome(
                self.status,
                output=self.output,
                checks=self.checks,
                http_traces=self.http_traces,
            )
            object.__setattr__(self, 'outcome_kind', resolved_kind)
        if not self.outcome_reason:
            object.__setattr__(
                self,
                'outcome_reason',
                summarize_outcome_reason(
                    resolved_kind,
                    status=self.status,
                    output=self.output,
                    checks=self.checks,
                    http_traces=self.http_traces,
                ),
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            'testpoint_id': self.testpoint_id,
            'revision_ver': self.revision_ver,
            'status': self.status,
            'output': self.output,
            'duration_ms': self.duration_ms,
            'checks': [check.to_dict() for check in self.checks],
            'http_traces': [trace.to_dict() for trace in self.http_traces],
            'outcome_kind': self.outcome_kind,
            'outcome_reason': self.outcome_reason,
            'perf_metrics': (
                self.perf_metrics.to_dict()
                if self.perf_metrics is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RevisionResult:
        raw_perf = data.get('perf_metrics')
        return cls(
            testpoint_id=data['testpoint_id'],
            revision_ver=data['revision_ver'],
            status=data['status'],
            output=data['output'],
            duration_ms=float(data.get('duration_ms', 0.0)),
            checks=tuple(
                CheckResult.from_dict(item)
                for item in data.get('checks', ())
            ),
            http_traces=tuple(
                HttpTrace.from_dict(item)
                for item in data.get('http_traces', ())
            ),
            outcome_kind=data.get('outcome_kind'),
            outcome_reason=data.get('outcome_reason', ''),
            perf_metrics=(
                PerformanceMetrics.from_dict(raw_perf)
                if isinstance(raw_perf, Mapping)
                else None
            ),
        )
