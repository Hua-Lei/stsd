"""把结果库的执行归属能力适配成执行控制端口。"""

from __future__ import annotations

from collections.abc import Callable

from stsd.shared.instance import INSTANCE_ID

from ..service_layer.unit_of_work import AbstractUnitOfWork as ResultUoW


class ResultsRunControl:
    """执行开始、心跳与取消检查；所有写操作都走独立的短事务。"""

    def __init__(
        self,
        uow_factory: Callable[[str], ResultUoW],
        owner_id: str = INSTANCE_ID,
    ) -> None:
        self._uow_factory = uow_factory
        self._owner_id = owner_id

    def begin(self, run_id: str, project_id: str) -> bool:
        with self._uow_factory(project_id) as uow:
            changed = uow.runs.begin_execution(run_id, self._owner_id)
            if changed:
                uow.commit()
        return changed

    def checkpoint(self, run_id: str, project_id: str) -> bool:
        with self._uow_factory(project_id) as uow:
            alive = uow.runs.heartbeat_run(run_id, self._owner_id)
            cancelled = uow.runs.cancel_requested(run_id)
            uow.commit()
        # 心跳失败说明这条 run 已经不属于本进程（被回收/已结束），也应当停止。
        return (not alive) or cancelled
