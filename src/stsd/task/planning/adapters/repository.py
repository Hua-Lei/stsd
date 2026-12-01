"""任务仓储。

仓储只做“取聚合 / 存聚合”，不开事务、不提交、不做业务判断。项目范围
由构造时传入的 ``project_id`` 决定。``project_id=None`` 只用于按
``task_id`` 读取任务的跨模块只读端口；这个模式不允许写，也不允许列表。
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import TaskNotFound
from ..domain.model import Task
from .orm import tasks


class TaskRepository(Protocol):
    @property
    def project_id(self) -> str | None: ...

    def get(self, task_id: str) -> Task | None: ...

    def save(self, *items: Task) -> None: ...

    def list_all(self) -> list[Task]: ...


class SqlAlchemyTaskRepository:
    def __init__(self, session: Session, project_id: str | None) -> None:
        self._session = session
        self._project_id = project_id

    @property
    def project_id(self) -> str | None:
        return self._project_id

    def get(self, task_id: str) -> Task | None:
        task = self._session.get(Task, task_id)
        if task is None:
            return None
        if self._project_id is not None and task.project_id != self._project_id:
            return None
        return task

    def save(self, *items: Task) -> None:
        if self._project_id is None:
            raise RuntimeError("unscoped task repository is read-only")
        for task in items:
            if task.project_id != self._project_id:
                raise TaskNotFound(task.task_id)
        self._session.add_all(items)
        self._session.flush()

    def list_all(self) -> list[Task]:
        if self._project_id is None:
            raise RuntimeError("unscoped task repository is read-only")
        stmt = (
            select(Task)
            .where(tasks.c.project_id == self._project_id)
            .order_by(tasks.c.created_at, tasks.c.task_id)
        )
        return list(self._session.scalars(stmt))
