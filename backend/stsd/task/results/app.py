"""结果子模块的用例入口（应用装配）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TypeVar

from sqlalchemy.orm import Session, sessionmaker

from stsd.shared.execution import HttpTrace

from .command import (
    CompareRuns,
    GetRevisionTraces,
    GetRun,
    ListRuns,
    RecordTaskResults,
)
from .service_layer import service
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .service_layer.views import RunComparisonView, RunSummary, RunView

CommandT = TypeVar("CommandT")
ResultT = TypeVar("ResultT")
TaskLookup = Callable[[str], object | None]


@dataclass(frozen=True)
class ResultsApp:
    """结果子模块的用例入口：每个字段只接收一个命令/请求对象。"""

    record_task_results: Callable[[RecordTaskResults], RunView]
    get_run: Callable[[GetRun], RunView]
    list_runs: Callable[[ListRuns], list[RunSummary]]
    get_revision_traces: Callable[[GetRevisionTraces], list[HttpTrace]]
    compare_runs: Callable[[CompareRuns], RunComparisonView]
    task_lookup: TaskLookup | None = None


def build_results_app(
    session_factory: sessionmaker[Session],
    task_lookup: TaskLookup | None = None,
) -> ResultsApp:
    def new_uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    def bind(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(), command)

        return bound

    bound_record = bind(service.record_task_results)

    def record(command: RecordTaskResults) -> RunView:
        if task_lookup is not None:
            command = _with_task_info(command, task_lookup(command.task_id))
        return bound_record(command)

    return ResultsApp(
        record_task_results=record,
        get_run=bind(service.get_run),
        list_runs=bind(service.list_runs),
        get_revision_traces=bind(service.get_revision_traces),
        compare_runs=bind(service.compare_runs),
        task_lookup=task_lookup,
    )


def _with_task_info(
    command: RecordTaskResults, task: object | None
) -> RecordTaskResults:
    """从任务读模型补充执行快照；读不到时保持命令原样。"""

    if task is None:
        return command

    names = dict(command.testpoint_names)
    for item in getattr(task, "items", ()) or ():
        testpoint_id = getattr(item, "testpoint_id", None)
        revision_ver = getattr(item, "revision_ver", None)
        name = getattr(item, "name", None)
        if (
            isinstance(testpoint_id, str)
            and isinstance(revision_ver, int)
            and isinstance(name, str)
            and name
        ):
            names[(testpoint_id, revision_ver)] = name

    task_name = getattr(task, "title", None)
    project_version = getattr(task, "project_version", None)
    return replace(
        command,
        task_name=task_name
        if isinstance(task_name, str)
        else command.task_name,
        project_version=project_version
        if isinstance(project_version, str)
        else command.project_version,
        testpoint_names=names,
    )
