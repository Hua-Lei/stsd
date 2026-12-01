'''组装根。

这是把模块装配成应用的地方，只做三件事：

1. 进程级 mapper 的启停。``clear_mappers()`` 作用于整个进程，映射的启停
   不属于任何单个模块。
2. 跨模块依赖的选择。把 Access 的读接口适配成用例库的版本端口，把用例库
   的读接口适配成执行器的修订读取端口。
3. 组装 ``AppContext``。调用方只看到 ``command -> 读模型`` 和 ``Executor``
   的入口；工作单元由模块的装配函数在内部按次创建，调用方看不到会话和事务。

任务读取端口由调用方注入。
``stsd.bootstrap`` 与 ``stsd.integration`` 是仅有的跨模块导入点。
'''

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from stsd.access import AccessApp, build_access_app
from stsd.access.adapters import orm as access_orm
from stsd.config import ExecutionSettings, StorageSettings
from stsd.executor import ExecutionStore, Executor, RevisionRunner
from stsd.executor.adapters.platform import default_platforms
from stsd.executor.adapters.sandbox import LocalSandboxFactory
from stsd.executor.platforms import PlatformRegistry
from stsd.executor.ports import (
    BindingLookup,
    PlatformAdapter,
    SandboxFactory,
    TaskReader,
    TestPointReader,
)
from stsd.integration.access import (
    AccessProjectConfigLookup,
    AccessProjectVersionLookup,
)
from stsd.integration.library import LibraryTestPointAdapter
from stsd.integration.library_reader import LibraryRevisionReader
from stsd.library import GetTestPointDetail, LibraryApp, build_library_app
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.library.ports import (
    ImplementationFileStore,
    ProjectVersionLookup,
)
from stsd.shared.events import (
    EventPublisher,
    MessageBus,
    TaskExecCompleted,
    TaskStarted,
)
from stsd.task import TaskApp
from stsd.task.planning import PlanningApp, build_planning_app
from stsd.task.planning.adapters import orm as planning_orm
from stsd.task.results import ResultRecordingSubscriber, build_results_app
from stsd.task.results.adapters import orm as results_orm


@dataclass(frozen=True)
class AppContext:
    publisher: EventPublisher
    access: AccessApp
    library: LibraryApp
    task: TaskApp
    executor: Executor

    def shutdown(self) -> None:
        self.executor.stop()

def start_mappers() -> None:
    '''启动 Access 、用例库和 Task 的 ORM 映射。重复调用安全。'''

    access_orm.start_mappers()
    library_orm.start_mappers()
    planning_orm.start_mappers()
    results_orm.start_mappers()

def reset_mappers() -> None:
    '''清空映射。

    ``clear_mappers()`` 是进程级的，清一次会把所有模块的映射一起清掉，所以
    这件事只在这里提供，模块门面上不暴露 ``stop_mappers``。
    '''

    access_orm.stop_mappers()


def bootstrap(
    session_factory: sessionmaker[Session],
    publisher: EventPublisher | None = None,
    project_versions: ProjectVersionLookup | None = None,
    file_store: ImplementationFileStore | None = None,
    *,
    task_reader: TaskReader | None = None,
    task_reader_factory: Callable[[PlanningApp], TaskReader] | None = None,
    testpoint_reader: TestPointReader | None = None,
    binding_lookup: BindingLookup | None = None,
    engine: Engine | None = None,
    work_root: str | Path | None = None,
    store: ExecutionStore | None = None,
    sandbox_factory: SandboxFactory | None = None,
    platform: PlatformAdapter | PlatformRegistry | None = None,
) -> AppContext:
    settings = ExecutionSettings()
    runtime = settings.runtime.strip().lower()
    if runtime not in ("local", "docker"):
        raise ValueError(
            f"STSD_RUNTIME must be 'local' or 'docker', got {settings.runtime!r}"
        )

    publisher = publisher or MessageBus()
    start_mappers()

    access = build_access_app(session_factory, publisher)
    lookup = project_versions or AccessProjectVersionLookup(
        access.get_project_version
    )
    files = file_store or LocalFileStore(StorageSettings().file_root)
    library = build_library_app(
        session_factory,
        project_versions=lookup,
        publisher=publisher,
        files=files,
    )

    catalog = LibraryTestPointAdapter(
        lambda testpoint_id, revision_ver: library.get_testpoint_detail(
            GetTestPointDetail(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
            )
        )
    )
    planning = build_planning_app(
        session_factory, catalog, lookup, publisher
    )
    results = build_results_app(session_factory)
    task = TaskApp(planning=planning, results=results)

    if task_reader is None:
        if task_reader_factory is None:
            raise ValueError(
                "bootstrap needs task_reader or task_reader_factory; "
                "the TaskReader adapter belongs to the executor side"
            )
        task_reader = task_reader_factory(planning)

    testpoint_reader = testpoint_reader or LibraryRevisionReader(library)
    binding_lookup = binding_lookup or AccessProjectConfigLookup(
        access.get_project
    )
    execution_store = store or ExecutionStore(
        engine or _engine_from_session_factory(session_factory)
    )
    execution_store.create_schema()

    if sandbox_factory is None:
        if runtime == "docker":
            from stsd.executor.adapters.sandbox import DockerSandboxFactory

            sandbox_factory = DockerSandboxFactory(
                network=settings.docker_network
            )
        else:
            sandbox_factory = LocalSandboxFactory(
                work_root if work_root is not None else settings.work_root
            )
    if platform is None:
        platform = PlatformRegistry(
            default_platforms(
                runtime=runtime, image_prefix=settings.docker_image
            )
        )
    elif not isinstance(platform, PlatformRegistry):
        platform = PlatformRegistry([platform])

    runner = RevisionRunner(
        sandbox_factory,
        platform,
        revision_timeout=settings.revision_timeout,
    )
    executor = Executor(
        store=execution_store,
        task_reader=task_reader,
        testpoint_reader=testpoint_reader,
        binding_lookup=binding_lookup,
        runner=runner,
        publisher=publisher,
        lease_seconds=settings.lease_seconds,
        poll_interval=settings.poll_interval,
    )

    if isinstance(publisher, MessageBus):
        publisher.subscribe(
            TaskStarted,
            lambda event: executor.exec_task(event.actor_id, event.task_id),
        )
        publisher.subscribe(
            TaskExecCompleted,
            ResultRecordingSubscriber(results).handle,
        )

    return AppContext(
        publisher=publisher,
        access=access,
        library=library,
        task=task,
        executor=executor,
    )


def _engine_from_session_factory(
    session_factory: sessionmaker[Session],
) -> Engine:
    bind = session_factory.kw.get('bind')
    if not isinstance(bind, Engine):
        raise TypeError(
            'bootstrap needs a session factory bound to an Engine'
        )
    return bind
