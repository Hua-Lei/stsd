'''任务仓储：Task（身份/元数据）与 Planning（计划）。

仓储只做“取聚合 / 存聚合”，不开事务、不提交、不做业务判断。事务边界由
``service_layer/unit_of_work.py`` 负责。

两个仓储都按 ``proj_id`` 注入项目范围：其他项目的任务/计划视为不存在。
'''

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, lazyload

from ..domain.errors import TaskNotFound
from ..domain.model import Planning, Task
from .orm import plans, tasks


class TaskRepository(Protocol):
    """Task 根聚合的仓储接口。"""

    @property
    def proj_id(self) -> str: ...

    def get(self, task_id: str) -> Task | None: ...
    def save(self, *tasks: Task) -> None: ...
    def list_all(self) -> list[Task]: ...


class SqlAlchemyTaskRepository:
    def __init__(self, session: Session, proj_id: str) -> None:
        self._session = session
        self._proj_id = proj_id

    @property
    def proj_id(self) -> str:
        return self._proj_id

    def get(self, task_id: str) -> Task | None:
        task = self._session.get(Task, task_id)
        if task is None or task.proj_id != self._proj_id:
            return None
        return task

    def save(self, *items: Task) -> None:
        for task in items:
            if task.proj_id != self._proj_id:
                raise TaskNotFound(task.task_id)
        self._session.add_all(items)
        self._session.flush()

    def list_all(self) -> list[Task]:
        stmt = (
            select(Task)
            .where(tasks.c.proj_id == self._proj_id)
            .order_by(tasks.c.created_at, tasks.c.task_id)
        )
        return list(self._session.scalars(stmt))


class PlanningRepository(Protocol):
    """Planning 聚合的仓储接口（保留 tasklist 命名，服务层沿用）。"""

    @property
    def proj_id(self) -> str: ...

    def get(self, task_id: str) -> Planning | None:
        """读取计划（含条目）；不存在或不属于本项目返回 None。"""
        ...

    def get_for_update(self, task_id: str) -> Planning | None:
        """写用例读取计划。SQLite 不支持行锁，with_for_update 会被忽略。"""
        ...

    def save(self, *plannings: Planning) -> None:
        """把聚合加入会话并 flush；commit / rollback 由 UoW 负责。"""
        ...

    def list_all(self, *, include_items: bool = False) -> list[Planning]:
        """按任务创建时间列出本项目计划；默认不加载条目。"""
        ...


class SqlAlchemyPlanningRepository:
    def __init__(self, session: Session, proj_id: str) -> None:
        self._session = session
        self._proj_id = proj_id

    @property
    def proj_id(self) -> str:
        return self._proj_id

    # ------------------------------------------------------------------ 读
    def get(self, task_id: str) -> Planning | None:
        """读取计划头 + 条目；不属于当前项目视为不存在。"""

        stmt = (
            select(Planning)
            .join(tasks, plans.c.task_id == tasks.c.task_id)
            .where(
                plans.c.task_id == task_id,
                tasks.c.proj_id == self._proj_id,
            )
        )
        return self._session.scalars(stmt).one_or_none()

    def get_for_update(self, task_id: str) -> Planning | None:
        """写用例读取；SQLite 没有行锁，写锁由 UoW 的 BEGIN IMMEDIATE 持有。"""

        stmt = (
            select(Planning)
            .join(tasks, plans.c.task_id == tasks.c.task_id)
            .where(
                plans.c.task_id == task_id,
                tasks.c.proj_id == self._proj_id,
            )
            .with_for_update()
        )
        return self._session.scalars(stmt).one_or_none()

    def list_all(self, *, include_items: bool = False) -> list[Planning]:
        """按任务创建时间列出本项目计划；默认不加载条目。"""

        stmt = (
            select(Planning)
            .join(tasks, plans.c.task_id == tasks.c.task_id)
            .where(tasks.c.proj_id == self._proj_id)
            .order_by(tasks.c.created_at, tasks.c.task_id)
        )
        if not include_items:
            stmt = stmt.options(lazyload(Planning.items))
        return list(self._session.scalars(stmt))

    # ------------------------------------------------------------------ 写
    def save(self, *plannings: Planning) -> None:
        self._session.add_all(plannings)
        self._session.flush()
