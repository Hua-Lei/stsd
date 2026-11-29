"""Task 模块自己的执行事件。

``TaskStarted`` 由 planning 发布，``TaskExecCompleted`` 由执行器完成后发布；
两者只属于 Task/结果链路，不进入 ``shared.events``。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from stsd.shared.execution_contract import ExecutionOutcome


@dataclass(frozen=True)
class TaskStarted:
    """任务清单已锁定并请求执行。"""

    execution_id: str
    project_id: str
    task_id: str
    environment_name: str
    base_url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    variables: Mapping[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 6.0
    kind: str = 'MANUAL'
    source_run_id: str | None = None


@dataclass(frozen=True)
class TaskExecCompleted:
    """执行器完成（或整体失败）后发布。"""

    execution_id: str
    project_id: str
    snapshot: Any
    outcome: ExecutionOutcome | None
    error_message: str | None
    environment_name: str
    base_url: str
    timeout_seconds: float = 6.0
    kind: str = 'MANUAL'
    source_run_id: str | None = None
