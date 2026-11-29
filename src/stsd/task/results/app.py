"""结果系统的用例入口（应用装配）。

模块门面里的服务函数形状是 ``(uow, command)``，工作单元由调用方提供，供
模块内测试和组合使用。本文件把基础设施装配进来，对应用外层只暴露
``command -> 冻结数据类``：工作单元在每次调用时新建，调用方看不到会话和事务。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from sqlalchemy.orm import Session, sessionmaker

from .command import (
    CancelRun,
    CloseRun,
    CloseStaleRuns,
    CompareRuns,
    DescribeActiveExecution,
    GetRun,
    ListRuns,
    MarkDispatched,
    RecordAbortedExecution,
    RecordExecution,
    RecordRun,
    ReserveExecution,
    SweepTimedOutRuns,
)
from .service_layer.ledger import (
    cancel_run,
    close_run,
    close_stale_runs,
    describe_active_execution,
    mark_dispatched,
    reserve_execution,
    sweep_timed_out_runs,
)
from .service_layer.service import (
    compare_runs,
    get_run,
    list_runs,
    record_aborted_execution,
    record_execution,
    record_run,
)
from .service_layer.views import (
    ExecutionWriteResult,
    RunComparison,
    RunDetail,
    RunSummary,
)
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)

CommandT = TypeVar("CommandT")
ResultT = TypeVar("ResultT")


@dataclass(frozen=True)
class ResultsApp:
    """结果系统的用例入口：每个字段只接收一个命令/请求对象。"""

    reserve_execution: Callable[[ReserveExecution], bool]
    mark_dispatched: Callable[[MarkDispatched], bool]
    sweep_timed_out_runs: Callable[[SweepTimedOutRuns], int]
    cancel_run: Callable[[CancelRun], bool]
    describe_active_execution: Callable[[DescribeActiveExecution], dict[str, Any] | None]
    close_run: Callable[[CloseRun], bool]
    close_stale_runs: Callable[[CloseStaleRuns], int]
    record_execution: Callable[[RecordExecution], ExecutionWriteResult]
    record_aborted_execution: Callable[[RecordAbortedExecution], ExecutionWriteResult]
    record_run: Callable[[RecordRun], ExecutionWriteResult]
    get_run: Callable[[GetRun], RunDetail]
    list_runs: Callable[[ListRuns], list[RunSummary]]
    compare_runs: Callable[[CompareRuns], RunComparison]


def build_results_app(
    session_factory: sessionmaker[Session],
) -> ResultsApp:
    """把结果系统的用例绑定成 ``command -> 冻结数据类`` 的可调用对象。

    应用不绑定项目；需要项目范围的命令携带 ``project_id`` 创建 UoW，
    全局维护命令（启动清理）使用不限定项目的 UoW。
    """

    def new_uow(project_id: str | None) -> AbstractUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory, project_id)

    def bind_project(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            project_id = getattr(command, "project_id", None)
            return use_case(new_uow(project_id), command)

        return bound

    def bind_global(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(None), command)

        return bound

    def bind_record_run(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(command.run.proj_id), command)

        return bound

    return ResultsApp(
        reserve_execution=bind_project(reserve_execution),
        mark_dispatched=bind_project(mark_dispatched),
        sweep_timed_out_runs=bind_project(sweep_timed_out_runs),
        cancel_run=bind_project(cancel_run),
        describe_active_execution=bind_project(describe_active_execution),
        close_run=bind_project(close_run),
        close_stale_runs=bind_global(close_stale_runs),
        record_execution=bind_project(record_execution),
        record_aborted_execution=bind_project(record_aborted_execution),
        record_run=bind_record_run(record_run),
        get_run=bind_project(get_run),
        list_runs=bind_project(list_runs),
        compare_runs=bind_project(compare_runs),
    )
