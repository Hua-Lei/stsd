"""执行结果与留证值对象。

执行器交付、结果系统落库与 Agent 读取共用这些形状；JSON 编解码跟着
值对象走，事件总线与事件载荷留在 ``stsd.shared.events``。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

RevisionStatus = Literal['passed', 'failed', 'error', 'not_run']
CheckStatus = Literal['passed', 'failed', 'error', 'skipped']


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

    def to_dict(self) -> dict[str, Any]:
        return {
            'check_name': self.check_name,
            'method': self.method,
            'url': self.url,
            'request_headers': dict(self.request_headers),
            'request_body': self.request_body,
            'status_code': self.status_code,
            'response_headers': dict(self.response_headers),
            'response_body': self.response_body,
            'duration_ms': self.duration_ms,
            'error': self.error,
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
        )


@dataclass(frozen=True)
class RevisionResult:
    """一次任务里某条修订的结果。

    ``output`` 是平台进程的原始输出，``not_run`` 时是没跑起来的原因。
    执行器不解析它，结果系统原样保存和展示；``checks`` 与 ``http_traces``
    是平台适配器按需交付的结构化留证，没有平台提供它们时为空。
    """

    testpoint_id: str
    revision_ver: int
    status: RevisionStatus
    output: str
    duration_ms: float = 0.0
    checks: tuple[CheckResult, ...] = ()
    http_traces: tuple[HttpTrace, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            'testpoint_id': self.testpoint_id,
            'revision_ver': self.revision_ver,
            'status': self.status,
            'output': self.output,
            'duration_ms': self.duration_ms,
            'checks': [check.to_dict() for check in self.checks],
            'http_traces': [trace.to_dict() for trace in self.http_traces],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RevisionResult:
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
        )
