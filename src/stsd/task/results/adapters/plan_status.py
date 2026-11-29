"""把结果库的派生查询适配成任务清单的执行状态端口。"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from stsd.shared.task_contract import ItemLastResult

from ..service_layer.unit_of_work import AbstractUnitOfWork as ResultUoW


class TaskExecStatusAdapter:
    """任务执行状态是派生值：不存列，每次读的时候从执行记录算。"""

    def __init__(self, uow_factory: Callable[[str], ResultUoW]) -> None:
        self._uow_factory = uow_factory

    def task_statuses(
        self, project_id: str, task_ids: Sequence[str]
    ) -> dict[str, str]:
        with self._uow_factory(project_id) as uow:
            return uow.runs.task_statuses(task_ids)

    def task_successes(
        self, project_id: str, task_ids: Sequence[str]
    ) -> dict[str, str]:
        with self._uow_factory(project_id) as uow:
            return uow.runs.task_successes(task_ids)

    def latest_item_execrec(
        self, project_id: str, task_id: str, revisions: Mapping[str, int]
    ) -> dict[str, ItemLastResult]:
        with self._uow_factory(project_id) as uow:
            raw = uow.runs.latest_item_execrec(task_id, revisions)
        return {
            testpoint_id: ItemLastResult(
                status=row["status"],
                error_type=row["error_type"],
                run_at=row["run_at"],
                duration_ms=row["duration_ms"],
                last_success_at=row.get("last_success_at"),
                revision_ver=row.get("revision_ver"),
                content_hash=row.get("content_hash"),
            )
            for testpoint_id, row in raw.items()
        }
