"""结果模块使用的计划快照 DTO。

快照契约定义在 ``stsd.shared.task_contract``；结果模块只读取，适配器负责从
planning 取数。这里保留重导出，作为结果模块的稳定门面。
"""

from __future__ import annotations

from stsd.shared.task_contract import (
    TaskPlanSnapshot,
    TaskPlanSnapshotItem,
    TaskPlanSnapshotPort,
)

__all__ = [
    "TaskPlanSnapshot",
    "TaskPlanSnapshotItem",
    "TaskPlanSnapshotPort",
]
