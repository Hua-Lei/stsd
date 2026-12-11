'''Agent 任务规划写端口的适配。

只在审批通过后调用。任务模块的业务错误（任务已锁定、版本不存在、钉选修订
不满足冻结条件等）统一折叠成 ``ToolFailure``，由写工具作为工具结果交回模型。
'''

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.ports import TaskWriter
from stsd.task.planning import (
    AddItems,
    CreateTask,
    PlanningApp,
    PlanningError,
)


class TaskWriterAdapter(TaskWriter):
    '''用任务规划模块的写接口实现 ``TaskWriter``。'''

    def __init__(self, planning: PlanningApp) -> None:
        self._planning = planning

    def create_task(
        self,
        project_id: str,
        project_version: str,
        title: str | None,
    ) -> dict[str, Any]:
        try:
            result = self._planning.create_task(
                CreateTask(
                    project_id=project_id,
                    project_version=project_version,
                    title=title,
                )
            )
        except PlanningError as exc:
            raise ToolFailure(exc.code, exc.message) from exc
        return {'task_id': result.task_id, 'status': result.status}

    def add_items(
        self,
        project_id: str,
        task_id: str,
        pins: Mapping[str, int],
    ) -> dict[str, Any]:
        try:
            result = self._planning.add_items(
                AddItems(
                    project_id=project_id,
                    task_id=task_id,
                    testpoint_ids=list(pins),
                    pin_versions=dict(pins),
                )
            )
        except PlanningError as exc:
            raise ToolFailure(exc.code, exc.message) from exc
        return {
            'task_id': result.task_id,
            'rev': result.rev,
            'added': [
                {
                    'testpoint_id': item.testpoint_id,
                    'revision_ver': item.revision_ver,
                    'name': item.name,
                }
                for item in result.added
            ],
            'rejected': [
                {
                    'testpoint_id': item.testpoint_id,
                    'reason': item.reason,
                }
                for item in result.rejected
            ],
        }
