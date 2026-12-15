'''任务规划读接口的执行器适配。

执行器只需要任务的状态和有序修订引用；``get_task_detail`` 是规划子模块
暴露的跨模块只读入口，不带项目过滤。任务不存在时该入口返回 ``None``，
适配后同样折叠为 ``None``。
'''

from __future__ import annotations

from collections.abc import Callable

from stsd.executor.records import TaskDetail, TaskItem
from stsd.task.planning import TaskView


class PlanningTaskReader:
    '''用规划子模块的读模型实现执行器的 ``TaskReader``。'''

    def __init__(
        self, get_task_detail: Callable[[str], TaskView | None]
    ) -> None:
        self._get_task_detail = get_task_detail

    def get_task(self, task_id: str) -> TaskDetail | None:
        task = self._get_task_detail(task_id)
        if task is None:
            return None
        return TaskDetail(
            task_id=task.task_id,
            project_id=task.project_id,
            project_version=task.project_version,
            status=task.status,
            items=tuple(
                TaskItem(
                    seq=item.seq,
                    testpoint_id=item.testpoint_id,
                    revision_ver=item.revision_ver,
                )
                for item in task.items
            ),
            env_id=task.env_id,
            config_snapshot=task.config_snapshot,
        )
