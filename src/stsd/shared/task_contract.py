"""任务上下文跨模块共享的读模型契约。

这些 DTO 与端口被 planning、results、executor 共同使用，因此放在
``shared``，避免 results 通过重新导出反过来依赖 planning。

- 快照 DTO：执行器/结果系统读取锁定计划；
- 历史 DTO：planning 的 preview 读取结果系统；
- 两者都不属于某一个模块的内部模型。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Sequence


# ---------------------------------------------------------------------------
# 执行输入快照
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TaskPlanSnapshotItem:
    """锁定计划中的一条测试点：执行所需的标识与实现正文。"""

    seq: int
    testpoint_id: str
    revision_ver: int
    content_hash: str
    title: str
    payload: Any

    @property
    def revision_key(self) -> tuple[str, int]:
        return (self.testpoint_id, self.revision_ver)


@dataclass(frozen=True)
class TaskPlanSnapshot:
    """锁定计划的只读快照；执行器读取它构造执行计划。"""

    proj_id: str
    task_id: str
    rev: int
    content_hash: str | None
    project_version: str
    title: str | None
    items: tuple[TaskPlanSnapshotItem, ...]


class TaskPlanSnapshotPort(Protocol):
    """使用方读取锁定计划的端口；适配器负责从 planning 取数。"""

    def get_snapshot(self, task_id: str, project_id: str) -> TaskPlanSnapshot:
        """读取已锁定计划；未锁定或缺少实现正文时抛错。"""
        ...


# ---------------------------------------------------------------------------
# 执行历史（results -> planning 的只读输入）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LastRun:
    """某个测试点在**全项目范围**内最近一次执行结果（不按修订/版本过滤）。

    ``revision_ver`` / ``content_hash`` / ``project_version`` 是这条事实的
    坐标；是否适用于当前计划由调用方（preview）判断。
    """

    revision_ver: int
    content_hash: str | None
    status: str  # 与执行器一致：passed | failed | error
    run_at: str
    duration_ms: int | None = None
    # 证据所属的项目版本；与任务版本不一致时视为“不适用”。
    project_version: str | None = None


@dataclass(frozen=True)
class DurationStat:
    """窗口内的耗时统计，用于 preview.summary.est_total_sec。"""

    median_ms: float
    samples: int = 0


@dataclass(frozen=True)
class ItemLastResult:
    """计划条目在“本任务内、指定修订”最近一次已完成执行的结果。

    只包含有条目证据的 ``SUCCEEDED`` / ``FAILED`` 执行；取消或失联回收的
    ``ABORTED`` 不产生条目结果，任务级状态仍会显示 ``ABORTED``。
    ``last_success_at`` 单独给出最近一次通过的时间。
    """

    status: str
    error_type: str | None
    run_at: str | None
    duration_ms: float | None = None
    last_success_at: str | None = None
    revision_ver: int | None = None
    content_hash: str | None = None


__all__ = [
    "DurationStat",
    "ItemLastResult",
    "LastRun",
    "TaskPlanSnapshot",
    "TaskPlanSnapshotItem",
    "TaskPlanSnapshotPort",
]
