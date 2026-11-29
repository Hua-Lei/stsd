"""执行器与结果模块共享的数据契约。

执行器只依赖这里定义的输入/输出形状，不依赖结果仓库；事件订阅者通过
``TaskStarted`` / ``TaskExecCompleted`` 在模块之间传递执行输入和结果。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Literal

StepStatus = Literal["passed", "failed", "error", "skipped"]
TestPointStatus = Literal["passed", "failed", "error"]
ExecutionStatus = Literal["completed", "aborted"]  # aborted 表示整体中止，可能有部分用例没跑完 


@dataclass(frozen=True)
class Environment:
    """一次执行的目标环境和默认变量；headers 会与用例 headers 合并。"""

    base_url: str
    headers: dict[str, str] = field(default_factory=dict)
    variables: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 6.0


@dataclass(frozen=True)
class ExecutionTestPoint:
    """执行器输入中的一条用例；用例修订号在用例库中全局唯一。"""

    seq: int
    testpoint_id: str
    revision_ver: int
    content_hash: str
    payload: Any

    @property
    def revision_key(self) -> tuple[str, int]:
        return (self.testpoint_id, self.revision_ver)

    @property
    def title(self) -> str:
        if isinstance(self.payload, dict):
            value = self.payload.get("title")
            if value is not None:
                return str(value)
        return self.testpoint_id


@dataclass(frozen=True)
class ExecutionPlan:
    """一次执行的完整输入：有序测试点 + 环境。

    ``cancel_check`` 可选：执行器在每个测试点之前调用它，返回 True 就停止
    并返回 ``status="aborted"``。它同时承担刷新心跳的职责。
    """

    testpoints: tuple[ExecutionTestPoint, ...]
    environment: Environment
    cancel_check: Callable[[], bool] | None = None


@dataclass(frozen=True)
class RequestRecord:
    """实际发出的请求；保留完整 URL 和合并后的 headers。"""

    method: str
    url: str
    headers: dict[str, str]
    query: dict[str, Any]
    body: Any


@dataclass(frozen=True)
class ResponseRecord:
    """收到的响应；status 为 None 表示没有收到响应。"""

    status: int | None
    headers: dict[str, str]
    body: Any
    elapsed_ms: float


@dataclass(frozen=True)
class AssertionRecord:
    """一条断言的预期/实际/结论；actual_missing 区分 null 和不存在。"""

    source: str
    op: str
    path: str | None
    expected: Any
    actual: Any
    actual_missing: bool
    passed: bool
    message: str


@dataclass(frozen=True)
class StepOutcome:
    """步骤级执行结果；error 表示没跑完，failed 表示断言不通过。"""

    index: int
    name: str
    status: StepStatus
    error_type: str | None = None
    message: str = ""
    request: RequestRecord | None = None
    response: ResponseRecord | None = None
    assertions: tuple[AssertionRecord, ...] = ()
    extracted: dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0


@dataclass(frozen=True)
class TestPointOutcome:
    """用例级执行结果；steps 保留完整证据。"""

    seq: int
    testpoint_id: str
    revision_ver: int
    content_hash: str
    title: str
    status: TestPointStatus
    error_type: str | None
    message: str
    steps: tuple[StepOutcome, ...]
    duration_ms: float
    started_at: datetime
    finished_at: datetime


@dataclass(frozen=True)
class ExecutionOutcome:
    """一次执行的整体返回；completed 表示跑完，aborted 表示整体中止。"""

    status: ExecutionStatus
    started_at: datetime
    finished_at: datetime
    testpoints: tuple[TestPointOutcome, ...]
