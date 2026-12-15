"""任务上下文的应用入口。

``TaskApp`` 只是把 planning、results 与 analysis 三个独立子应用放在同一个
对象上，不转发方法、不共享事务：计划、结果与研判各有自己的聚合、仓储和
工作单元。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from stsd.shared.events import EventPublisher

from .analysis import AnalysisApp, RunEvidenceReader, build_analysis_app
from .planning import (
    PlanningApp,
    ProjectConfigLookup,
    ProjectVersionLookup,
    TestPointCatalog,
    build_planning_app,
)
from .results import ResultsApp, build_results_app


@dataclass(frozen=True)
class TaskApp:
    planning: PlanningApp
    results: ResultsApp
    analysis: AnalysisApp


def build_task_app(
    session_factory: sessionmaker[Session],
    testpoints: TestPointCatalog,
    project_versions: ProjectVersionLookup,
    project_configs: ProjectConfigLookup,
    publisher: EventPublisher | None = None,
    *,
    analysis_reader: RunEvidenceReader,
) -> TaskApp:
    planning = build_planning_app(
        session_factory,
        testpoints,
        project_versions,
        project_configs,
        publisher,
    )
    results = build_results_app(
        session_factory, task_lookup=planning.get_task_detail
    )
    return TaskApp(
        planning=planning,
        results=results,
        analysis=build_analysis_app(session_factory, analysis_reader),
    )
