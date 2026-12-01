"""结果子模块的用例入口（应用装配）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session, sessionmaker

from .command import GetRun, ListRuns, RecordTaskResults
from .service_layer import service
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .service_layer.views import RunSummary, RunView

CommandT = TypeVar("CommandT")
ResultT = TypeVar("ResultT")


@dataclass(frozen=True)
class ResultsApp:
    """结果子模块的用例入口：每个字段只接收一个命令/请求对象。"""

    record_task_results: Callable[[RecordTaskResults], RunView]
    get_run: Callable[[GetRun], RunView]
    list_runs: Callable[[ListRuns], list[RunSummary]]


def build_results_app(
    session_factory: sessionmaker[Session],
) -> ResultsApp:
    def new_uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    def bind(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(), command)

        return bound

    return ResultsApp(
        record_task_results=bind(service.record_task_results),
        get_run=bind(service.get_run),
        list_runs=bind(service.list_runs),
    )
