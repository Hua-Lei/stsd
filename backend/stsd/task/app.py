"""任务上下文的应用入口。

``TaskApp`` 只是把 planning 与 results 两个独立子应用放在同一个对象上，
不转发方法、不共享事务：计划与结果各有自己的聚合、仓储与工作单元。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from stsd.shared.events import EventPublisher

from .planning import (
    PlanningApp,
    ProjectVersionLookup,
    TestPointCatalog,
    build_planning_app,
)
from .results import ResultsApp, build_results_app


@dataclass(frozen=True)
class TaskApp:
    planning: PlanningApp
    results: ResultsApp


def build_task_app(
    session_factory: sessionmaker[Session],
    testpoints: TestPointCatalog,
    project_versions: ProjectVersionLookup,
    publisher: EventPublisher | None = None,
) -> TaskApp:
    planning = build_planning_app(
        session_factory,
        testpoints,
        project_versions,
        publisher,
    )
    return TaskApp(
        planning=planning,
        results=build_results_app(
            session_factory, task_lookup=planning.get_task_detail
        ),
    )
