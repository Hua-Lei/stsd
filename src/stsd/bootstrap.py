'''组装根。

这是把模块装配成应用的地方，只做三件事：

1. 进程级 mapper 的启停。``clear_mappers()`` 作用于整个进程，映射的启停
   不属于任何单个模块。
2. 跨模块依赖的选择。把 Access 已经装配好的读接口适配成用例库和任务清单的
   ``ProjectVersionLookup``，把用例库的读接口适配成任务清单的
   ``TestPointLibraryPort``。
3. 组装 ``AppContext`` / ``ExperimentContext``。调用方只看到
   ``command -> 读模型`` 的入口；工作单元由模块的装配函数在内部按次创建，
   调用方看不到会话和事务。

模块门面仍保留 ``(uow[, dep], command)`` 形状，供模块内测试和组合使用；
``stsd.bootstrap`` 与 ``stsd.integration`` 是仅有的跨模块导入点。
'''

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from stsd.access import AccessApp, build_access_app
from stsd.access.adapters import orm as access_orm
from stsd.analysis import AnalysisApp, build_analysis_app
from stsd.analysis.adapters.orm import start_mappers as start_analysis_mappers
from stsd.executor import ExecutionSubscriber, HttpExecutorAdapter
from stsd.integration.access import AccessProjectVersionLookup
from stsd.integration.library import LibraryTestPointAdapter
from stsd.integration.planning import (
    DecodingSnapshotPort,
    TaskPlanSnapshotAdapter,
)
from stsd.integration.results import ResultsRunReadAdapter
from stsd.library import GetTestPointDetail, LibraryApp, build_library_app
from stsd.library.adapters import orm as library_orm
from stsd.library.ports import ProjectVersionLookup
from stsd.shared.events import (
    AsyncEventBus,
    EventPublisher,
    NullPublisher,
    TaskExecCompleted,
    TaskStarted,
)
from stsd.task import (
    PlanningUnitOfWork,
    ResultsUnitOfWork,
    TaskApp,
    build_task_app,
)
from stsd.task.planning import TestPointLibraryPort
from stsd.task.planning.adapters.orm import start_mappers as start_planning_mappers
from stsd.task.results import (
    CloseStaleRuns,
    GetRun,
    HeartbeatRuns,
    ResultError,
    ResultRecordingSubscriber,
    SweepTimedOutRuns,
    build_results_app,
    close_stale_runs,
    get_run,
    heartbeat_runs,
    sweep_timed_out_runs,
)
from stsd.task.results.adapters.ledger import ResultsExecutionLedger
from stsd.task.results.adapters.orm import start_mappers as start_result_mappers
from stsd.task.results.adapters.run_control import ResultsRunControl
from stsd.task.results.adapters.plan_history import PlanHistoryAdapter
from stsd.task.results.adapters.plan_status import TaskExecStatusAdapter
from stsd.shared.instance import INSTANCE_ID


@dataclass(frozen=True)
class AppContext:
    '''Access 与用例库的用例入口。'''

    publisher: EventPublisher
    access: AccessApp
    library: LibraryApp


@dataclass(frozen=True)
class ExperimentContext:
    '''实验平台的完整入口：Access、用例库、Task（计划 + 结果）、Analysis 与事件总线。

    ``task`` 是统一入口：``ctx.task.start_task(...)`` 走计划子模块，
    ``ctx.task.get_run(...)`` 走结果子模块；需要显式命名空间时用
    ``ctx.task.planning`` / ``ctx.task.results``。
    '''

    stsd: AppContext
    task: TaskApp
    analysis: AnalysisApp
    bus: AsyncEventBus
    _reaper_stop: threading.Event | None = None
    _reaper_thread: threading.Thread | None = None

    @property
    def publisher(self) -> EventPublisher:
        return self.bus

    @property
    def access(self) -> AccessApp:
        return self.stsd.access

    @property
    def library(self) -> LibraryApp:
        return self.stsd.library

    def shutdown(self) -> None:
        self.bus.shutdown()
        if self._reaper_stop is not None:
            self._reaper_stop.set()
        if self._reaper_thread is not None:
            self._reaper_thread.join(timeout=5)


def start_mappers() -> None:
    '''启动 Access、用例库、Task（计划 + 结果）、Analysis 的 ORM 映射。重复调用安全。'''

    access_orm.start_mappers()
    library_orm.start_mappers()
    start_planning_mappers()
    start_result_mappers()
    start_analysis_mappers()


def reset_mappers() -> None:
    '''清空映射。

    ``clear_mappers()`` 是进程级的，清一次会把所有模块的映射一起清掉，所以
    这件事只在这里提供，模块门面上不暴露 ``stop_mappers``。
    '''

    access_orm.stop_mappers()


def build_library_port(library: LibraryApp) -> TestPointLibraryPort:
    '''把用例库读接口适配成 TaskList 的端口。'''

    return LibraryTestPointAdapter(
        lambda testpoint_id, revision_ver: library.get_testpoint_detail(
            GetTestPointDetail(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
            )
        )
    )


logger = logging.getLogger(__name__)

# 启动清理在整个进程里只做一次：所有项目一起清理。
_cleanup_lock = threading.Lock()
_cleaned_once = False


def _cleanup_stale_once(
    session_factory: sessionmaker[Session],
    heartbeat_ttl_seconds: float = 60.0,
) -> int:
    global _cleaned_once
    with _cleanup_lock:
        if _cleaned_once:
            return 0
        count = close_stale_runs(
            ResultsUnitOfWork(session_factory, None),
            CloseStaleRuns(heartbeat_ttl_seconds=heartbeat_ttl_seconds),
        )
        _cleaned_once = True
    if count:
        logger.warning("startup cleanup: %d aborted", count)
    return count


def _start_reaper(
    session_factory: sessionmaker[Session], interval: float
) -> tuple[threading.Event | None, threading.Thread | None]:
    '''定期回收卡住的执行（所属进程失联 / 执行超时），覆盖所有项目。'''

    if interval <= 0:
        return None, None
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(interval):
            try:
                # 先刷新心跳，再回收“心跳过期”的记录：存活进程的 run 不会被误杀。
                heartbeat_runs(
                    ResultsUnitOfWork(session_factory, None),
                    HeartbeatRuns(owner_id=INSTANCE_ID),
                )
                sweep_timed_out_runs(
                    ResultsUnitOfWork(session_factory, None),
                    SweepTimedOutRuns(),
                )
            except Exception:
                logger.exception("sweep timed out runs failed")

    thread = threading.Thread(
        target=loop, name="run-reaper", daemon=True
    )
    thread.start()
    return stop, thread


def bootstrap(
    session_factory: sessionmaker[Session],
    publisher: EventPublisher | None = None,
    project_versions: ProjectVersionLookup | None = None,
) -> AppContext:
    '''装配 Access 与用例库。

    ``project_versions`` 缺省把 Access 的读接口适配成用例库的端口；测试
    可以注入内存实现，从而在不建 Access 数据的情况下测用例库。
    '''

    start_mappers()

    publisher = publisher or NullPublisher()
    access = build_access_app(session_factory, publisher)
    lookup = project_versions or AccessProjectVersionLookup(
        access.get_project_version
    )
    library = build_library_app(
        session_factory, project_versions=lookup, publisher=publisher
    )
    return AppContext(publisher=publisher, access=access, library=library)


def bootstrap_experiment(
    session_factory: sessionmaker[Session],
    *,
    publisher: EventPublisher | None = None,
    project_versions: ProjectVersionLookup | None = None,
    testpoints: TestPointLibraryPort | None = None,
    stsd: AppContext | None = None,
    sweep_interval_seconds: float = 30.0,
) -> ExperimentContext:
    '''装配整个实验平台（不绑定项目）。

    - ``stsd`` 允许复用已经装配好的 Access + 用例库；
    - ``project_versions`` 同时供用例库和任务清单确认项目版本；
    - ``testpoints`` 缺省用真实的用例库适配器，测试可以注入内存实现；
    - ``sweep_interval_seconds`` 是回收卡住执行的扫描间隔，<= 0 关闭。

    项目范围由每个命令的 ``project_id`` 决定；TaskApp 只装配一次。
    '''

    start_mappers()
    if stsd is None:
        stsd = bootstrap(
            session_factory,
            publisher=publisher,
            project_versions=project_versions,
        )
    lookup = project_versions or AccessProjectVersionLookup(
        stsd.access.get_project_version
    )
    port = testpoints or build_library_port(stsd.library)

    # 启动清理：进程重启时把所有项目残留的 RUNNING 追认为 ABORTED。
    _cleanup_stale_once(session_factory)

    results_app = build_results_app(session_factory)
    ledger = ResultsExecutionLedger(results_app)
    exec_status = TaskExecStatusAdapter(
        lambda project_id: ResultsUnitOfWork(
            session_factory, project_id, immediate=False
        )
    )

    history = PlanHistoryAdapter(
        lambda project_id: ResultsUnitOfWork(
            session_factory, project_id, immediate=False
        )
    )

    def planning_uow(project_id: str) -> PlanningUnitOfWork:
        return PlanningUnitOfWork(
            session_factory,
            project_id,
            port,
            history,
            executions=exec_status,
        )

    snapshots = DecodingSnapshotPort(TaskPlanSnapshotAdapter(planning_uow))

    def read_run(run_id: str) -> Any:
        try:
            return get_run(
                ResultsUnitOfWork(session_factory, None),
                GetRun(run_id=run_id),
            )
        except ResultError as exc:
            if exc.code == "RUN_NOT_FOUND":
                return None
            raise

    bus = AsyncEventBus()
    executor_subscriber = ExecutionSubscriber(
        snapshots,
        bus,
        HttpExecutorAdapter(),
        control=ResultsRunControl(
            lambda project_id: ResultsUnitOfWork(
                session_factory, project_id
            )
        ),
    )
    results_subscriber = ResultRecordingSubscriber(
        lambda project_id: ResultsUnitOfWork(session_factory, project_id)
    )
    bus.subscribe(TaskStarted, executor_subscriber.handle)
    bus.subscribe(TaskExecCompleted, results_subscriber.handle)

    reaper_stop, reaper_thread = _start_reaper(
        session_factory, sweep_interval_seconds
    )

    return ExperimentContext(
        stsd=stsd,
        task=build_task_app(
            session_factory,
            port,
            lookup,
            history,
            executions=exec_status,
            ledger=ledger,
            publisher=bus,
        ),
        analysis=build_analysis_app(
            session_factory, ResultsRunReadAdapter(read_run)
        ),
        bus=bus,
        _reaper_stop=reaper_stop,
        _reaper_thread=reaper_thread,
    )
