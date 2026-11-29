"""结果系统模块。

接收执行结果并保存：RunRecord 是执行记录，TestPointResult 是逐条结果，
StepResult 是逐步骤证据。分析报告与回归/补测建议由 ``stsd.analysis`` 提供。

模块门面的服务接口形状为 ``(uow, command)``，命令与读请求对象见
``results.command``。应用外层使用 ``build_results_app`` 装配好的
``ResultsApp``：每个用例只接收一个 command，工作单元在内部注入。
"""

from .app import ResultsApp, build_results_app
from .command import (
    CancelRun,
    CloseRun,
    CloseStaleRuns,
    CompareRuns,
    DescribeActiveExecution,
    GetRun,
    HeartbeatRuns,
    ListRuns,
    MarkDispatched,
    RecordAbortedExecution,
    RecordExecution,
    RecordRun,
    ReserveExecution,
    SweepTimedOutRuns,
)
from .domain.errors import ErrorCode, ResultError, RunNotFound
from .domain.model import (
    RunKind,
    RunRecord,
    RunStatus,
    StepResult,
    StepStatus,
    TestPointResult,
    TestPointStatus,
)
from .service_layer.views import (
    CompareRow,
    ExecutionWriteResult,
    RunComparison,
    RunDetail,
    RunSummary,
    RunTestPointView,
)
from .ports import TaskPlanSnapshot, TaskPlanSnapshotItem, TaskPlanSnapshotPort
from .service_layer.ledger import (
    cancel_run,
    close_run,
    close_stale_runs,
    describe_active_execution,
    heartbeat_runs,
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
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .subscriber import ResultRecordingSubscriber

__all__ = [
    "AbstractUnitOfWork",
    "CancelRun",
    "CloseRun",
    "CloseStaleRuns",
    "CompareRuns",
    "CompareRow",
    "DescribeActiveExecution",
    "ErrorCode",
    "ExecutionWriteResult",
    "GetRun",
    "HeartbeatRuns",
    "ListRuns",
    "MarkDispatched",
    "RecordAbortedExecution",
    "RecordExecution",
    "RecordRun",
    "ReserveExecution",
    "SweepTimedOutRuns",
    "ResultError",
    "ResultRecordingSubscriber",
    "ResultsApp",
    "RunComparison",
    "RunDetail",
    "RunKind",
    "RunNotFound",
    "RunRecord",
    "RunStatus",
    "RunSummary",
    "RunTestPointView",
    "SqlAlchemyUnitOfWork",
    "StepResult",
    "StepStatus",
    "TaskPlanSnapshot",
    "TaskPlanSnapshotItem",
    "TaskPlanSnapshotPort",
    "TestPointResult",
    "TestPointStatus",
    "build_results_app",
    "cancel_run",
    "close_run",
    "close_stale_runs",
    "compare_runs",
    "describe_active_execution",
    "get_run",
    "heartbeat_runs",
    "list_runs",
    "mark_dispatched",
    "record_aborted_execution",
    "record_execution",
    "record_run",
    "reserve_execution",
    "sweep_timed_out_runs",
]
