"""执行结果子模块。

接收 ``TaskExecCompleted`` 并把事件里的修订结论原样保存；提供按 ``run_id``
或 ``task_id`` 的只读查询。不登记执行、不推断状态、不解析输出。
"""

from .app import ResultsApp, build_results_app
from .command import (
    CompareRuns,
    GetRevisionTraces,
    GetRun,
    ListRuns,
    RecordTaskResults,
)
from .domain.errors import (
    InvalidArgument,
    InvalidEvent,
    ResultError,
    RunNotFound,
)
from .domain.model import ResultStatus, RevisionResultRecord, RunRecord
from .service_layer.service import (
    compare_runs,
    get_revision_traces,
    get_run,
    list_runs,
    record_task_results,
)
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .service_layer.views import (
    CheckDiffView,
    RevisionResultView,
    RunComparisonItemView,
    RunComparisonSummary,
    RunComparisonView,
    RunSummary,
    RunView,
)
from .subscriber import ResultRecordingSubscriber

__all__ = [
    "AbstractUnitOfWork",
    "CheckDiffView",
    "CompareRuns",
    "GetRevisionTraces",
    "GetRun",
    "InvalidArgument",
    "InvalidEvent",
    "ListRuns",
    "RecordTaskResults",
    "ResultError",
    "ResultRecordingSubscriber",
    "ResultStatus",
    "ResultsApp",
    "RevisionResultRecord",
    "RevisionResultView",
    "RunComparisonItemView",
    "RunComparisonSummary",
    "RunComparisonView",
    "RunNotFound",
    "RunRecord",
    "RunSummary",
    "RunView",
    "SqlAlchemyUnitOfWork",
    "build_results_app",
    "compare_runs",
    "get_revision_traces",
    "get_run",
    "list_runs",
    "record_task_results",
]
