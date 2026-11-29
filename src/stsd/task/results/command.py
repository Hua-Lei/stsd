"""结果系统服务层的命令与读请求对象。

除全局维护命令外，每个命令携带 ``project_id``；应用装配不再绑定项目。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from stsd.shared.execution_contract import ExecutionOutcome

from .domain.model import RunKind, RunRecord
from .ports import TaskPlanSnapshot


# ---------------------------------------------------------------------------
# 写命令
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ReserveExecution:
    """在发起执行时登记一条 RUNNING 记录（两段式的前半段）。

    ``run_id`` 由 Planning 在 ``StartTask`` 里生成；同一个值会出现在
    ``TaskStarted`` / ``TaskExecCompleted`` 里，作为整条链路的幂等键。
    """

    project_id: str
    run_id: str
    task_id: str
    plan_rev: int
    plan_content_hash: str | None
    project_version: str
    kind: RunKind | str = RunKind.MANUAL
    environment_name: str = "default"
    base_url: str = ""
    timeout_seconds: float = 6.0
    source_run_id: str | None = None
    total_items: int = 0


@dataclass(frozen=True)
class CloseRun:
    """把一条 RUNNING 收尾为终态；已收尾时返回 False。"""

    project_id: str
    run_id: str
    status: str
    summary: dict[str, Any] | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class CloseStaleRuns:
    """启动清理：回收**所有项目**中所属进程已失联的 RUNNING。"""

    reason: str = "进程重启，执行被中断"
    heartbeat_ttl_seconds: float = 60.0


@dataclass(frozen=True)
class MarkDispatched:
    project_id: str
    run_id: str


@dataclass(frozen=True)
class HeartbeatRuns:
    """刷新本进程名下 RUNNING 的心跳（所有项目）。"""

    owner_id: str


@dataclass(frozen=True)
class CancelRun:
    run_id: str
    project_id: str | None = None


@dataclass(frozen=True)
class DescribeActiveExecution:
    task_id: str
    project_id: str | None = None


@dataclass(frozen=True)
class SweepTimedOutRuns:
    """回收卡住的执行；``project_id=None`` 表示扫描所有项目。"""

    project_id: str | None = None
    task_id: str | None = None
    heartbeat_ttl_seconds: float = 60.0
    stale_seconds: float = 7200.0


@dataclass(frozen=True)
class RecordExecution:
    project_id: str
    run_id: str
    snapshot: TaskPlanSnapshot
    outcome: ExecutionOutcome
    environment_name: str
    base_url: str
    timeout_seconds: float = 6.0
    kind: RunKind | str = RunKind.MANUAL
    source_run_id: str | None = None


@dataclass(frozen=True)
class RecordAbortedExecution:
    project_id: str
    run_id: str
    snapshot: TaskPlanSnapshot | None
    error_message: str
    environment_name: str
    base_url: str
    timeout_seconds: float = 6.0
    kind: RunKind | str = RunKind.MANUAL
    source_run_id: str | None = None


@dataclass(frozen=True)
class RecordRun:
    run: RunRecord


# ---------------------------------------------------------------------------
# 读请求
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GetRun:
    run_id: str
    include_steps: bool = True
    project_id: str | None = None


@dataclass(frozen=True)
class ListRuns:
    task_id: str | None = None
    limit: int = 50
    project_id: str | None = None


@dataclass(frozen=True)
class CompareRuns:
    base_run_id: str
    variant_run_id: str
    project_id: str | None = None
