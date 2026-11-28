'''组装根。

这是把模块装配成应用的地方，只做三件事：

1. 进程级 mapper 的启停。``clear_mappers()`` 作用于整个进程，映射的启停
   不属于任何单个模块。
2. 跨模块依赖的选择。把 Access 的读接口适配成用例库的版本端口，把用例库
   的读接口适配成执行器的修订读取端口。
3. 组装 ``AppContext``。调用方只看到 ``command -> 读模型`` 和 ``Executor``
   的入口；工作单元由模块的装配函数在内部按次创建，调用方看不到会话和事务。

任务读取端口由调用方注入；TaskList 适配在 Task 模块调整后再接。
``stsd.bootstrap`` 与 ``stsd.integration`` 是仅有的跨模块导入点。
'''

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from stsd.access import AccessApp, build_access_app
from stsd.access.adapters import orm as access_orm
from stsd.config import ExecutionSettings, StorageSettings
from stsd.executor import ExecutionStore, Executor, RevisionRunner
from stsd.executor.adapters.platform import PytestPlatform
from stsd.executor.adapters.sandbox import (
    DockerSandboxFactory,
    LocalSandboxFactory,
)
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
from stsd.integration.library import LibraryRevisionReader
from stsd.library import LibraryApp, build_library_app
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.library.ports import ImplementationFileStore, ProjectVersionLookup
from stsd.shared.events import EventPublisher, NullPublisher


@dataclass(frozen=True)
class AppContext:
    '''Access、用例库与执行器的用例入口。'''

    publisher: EventPublisher
    access: AccessApp
    library: LibraryApp
    executor: Executor


def start_mappers() -> None:
    '''启动 Access 与用例库的 ORM 映射。重复调用安全。'''

    access_orm.start_mappers()
    library_orm.start_mappers()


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
    task_reader: TaskReader,
    testpoint_reader: TestPointReader | None = None,
    binding_lookup: BindingLookup | None = None,
    engine: Engine | None = None,
    work_root: str | Path | None = None,
    store: ExecutionStore | None = None,
    sandbox_factory: SandboxFactory | None = None,
    platform: PlatformAdapter | None = None,
) -> AppContext:
    '''装配 Access、用例库与执行器。

    ``task_reader`` 是任务清单的只读端口；TaskList 的适配等 Task 模块调整
    后再实现。``STSD_RUNTIME`` 为 ``local`` 时用子进程沙箱和当前解释器里的
    pytest，不安装声明里的依赖；为 ``docker`` 时用 ``python:<版本>-slim``
    容器并在容器里安装依赖。
    '''
    settings = ExecutionSettings()
    runtime = settings.runtime.strip().lower()
    if runtime not in ('local', 'docker'):
        raise ValueError(
            f'STSD_RUNTIME must be "local" or "docker", got {settings.runtime!r}'
        )
    publisher = publisher or NullPublisher()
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

    testpoint_reader = testpoint_reader or LibraryRevisionReader(library)
    binding_lookup = binding_lookup or AccessProjectConfigLookup(
        access.get_project
    )
    execution_store = store or ExecutionStore(
        engine or _engine_from_session_factory(session_factory)
    )
    execution_store.create_schema()

    if sandbox_factory is None:
        if runtime == 'docker':
            sandbox_factory = DockerSandboxFactory(
                image_prefix=settings.docker_image,
                network=settings.docker_network,
            )
        else:
            sandbox_factory = LocalSandboxFactory(
                work_root if work_root is not None else settings.work_root
            )
    if platform is None:
        if runtime == 'docker':
            platform = PytestPlatform(
                python='python',
                install_pytest=True,
                install_requirements=True,
            )
        else:
            platform = PytestPlatform(
                python=sys.executable,
                install_pytest=False,
                install_requirements=False,
            )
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
    return AppContext(
        publisher=publisher,
        access=access,
        library=library,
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
