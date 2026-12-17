'''组装根。

这是把模块装配成应用的地方，只做三件事：

1. 进程级 mapper 的启停、所有模块的建表，以及旧数据中创建者成员关系的
   补齐。``clear_mappers()`` 作用于整个进程，映射的启停不属于任何单个模块。
2. 跨模块依赖的选择。把 Access 的读接口适配成用例库的版本端口，把用例库
   的读接口适配成执行器的修订读取端口，把任务规划的读接口适配成执行器的
   任务读取端口，把结果与任务的读接口适配成失败研判的结果读取端口。
3. 组装 ``AppContext``。调用方只看到 ``command -> 读模型`` 和 ``Executor``
   的入口；工作单元由模块的装配函数在内部按次创建，调用方看不到会话和事务。

``stsd.bootstrap`` 与 ``stsd.integration`` 是仅有的跨模块导入点。
'''

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Engine, delete, insert, select
from sqlalchemy.orm import Session, sessionmaker

from stsd.access import AccessApp, build_access_app
from stsd.access.adapters import orm as access_orm
from stsd.agent import (
    AgentApp,
    AgentDeps,
    AgentSettings,
    LLMClient,
    build_agent_app,
)
from stsd.agent import store as agent_store
from stsd.agent.adapters import (
    ConfigurableLLMClient,
    LLMConfigStore,
    LLMConnectionConfig,
)
from stsd.agent.store import recover_interrupted as recover_agent_turns
from stsd.config import (
    AgentRuntimeSettings,
    AuthSettings,
    ExecutionSettings,
    ExportSettings,
    LLMSettings,
    StorageSettings,
)
from stsd.executor import ExecutionStore, Executor, RevisionRunner
from stsd.executor import store as executor_store
from stsd.executor.adapters.auth import HttpAuthResolver
from stsd.executor.adapters.hooks import HttpHookCaller
from stsd.executor.adapters.platform import default_platforms
from stsd.executor.adapters.sandbox import LocalSandboxFactory
from stsd.executor.platforms import PlatformRegistry
from stsd.executor.ports import PlatformAdapter, SandboxFactory
from stsd.integration.access import (
    AccessProjectConfigLookup,
    AccessProjectVersionLookup,
)
from stsd.integration.analysis_assistant import LLMAnalysisAssistant
from stsd.integration.analysis_reader import (
    AccessAnalysisProjectNameReader,
    ResultsAnalysisReader,
)
from stsd.integration.agent import (
    AccessEnvironmentReader,
    AccessEnvironmentWriter,
    AccessProjectContextReader,
    LibraryAgentReader,
    LibraryWriterAdapter,
    ResultsAgentRunReader,
    TaskWriterAdapter,
    TrialRunnerAdapter,
)
from stsd.integration.library import LibraryTestPointAdapter
from stsd.integration.library_reader import LibraryRevisionReader
from stsd.integration.task_reader import PlanningTaskReader
from stsd.integration.version_coverage import AnalysisVersionScopeReader
from stsd.library import GetTestPointDetail, LibraryApp, build_library_app
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.library.ports import ImplementationFileStore
from stsd.shared.events import (
    EventPublisher,
    MessageBus,
    TaskExecCompleted,
    TaskStarted,
)
from stsd.task import TaskApp
from stsd.task.analysis import build_analysis_app
from stsd.task.analysis.adapters import orm as analysis_orm
from stsd.task.analysis.adapters.files import LocalAnalysisExporter
from stsd.task.planning import PlanningApp, build_planning_app
from stsd.task.planning.adapters import orm as planning_orm
from stsd.task.results import (
    ResultRecordingSubscriber,
    ResultsApp,
    build_results_app,
)
from stsd.task.results.adapters import orm as results_orm


# ---------------------------------------------------------------------------
# 应用上下文
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AppContext:
    publisher: EventPublisher
    auth: AuthSettings
    access: AccessApp
    library: LibraryApp
    task: TaskApp
    executor: Executor
    agent: AgentApp
    purge_project_data: Callable[[str], None]

    def shutdown(self) -> None:
        self.executor.stop()


# ---------------------------------------------------------------------------
# 进程级 ORM 生命周期
# ---------------------------------------------------------------------------
def start_mappers() -> None:
    '''启动 Access、用例库与 Task 的 ORM 映射。重复调用安全。'''

    access_orm.start_mappers()
    library_orm.start_mappers()
    planning_orm.start_mappers()
    results_orm.start_mappers()
    analysis_orm.start_mappers()


def reset_mappers() -> None:
    '''清空映射。

    ``clear_mappers()`` 是进程级的，清一次会把所有模块的映射一起清掉，所以
    这件事只在这里提供，模块门面上不暴露 ``stop_mappers``。
    '''

    access_orm.stop_mappers()


# ---------------------------------------------------------------------------
# 装配
# ---------------------------------------------------------------------------
def bootstrap(
    session_factory: sessionmaker[Session],
    publisher: EventPublisher | None = None,
    file_store: ImplementationFileStore | None = None,
    *,
    work_root: str | Path | None = None,
    sandbox_factory: SandboxFactory | None = None,
    platform: PlatformAdapter | PlatformRegistry | None = None,
    llm: LLMClient | None = None,
) -> AppContext:
    '''按依赖顺序装配模块与执行器；显式传入的依赖替换默认实现。'''

    # ---- 配置与基础设施 ----
    settings, runtime = _load_execution_settings()
    auth = AuthSettings()
    llm_client, llm_config_store = _build_llm(llm)
    if publisher is None:
        publisher = MessageBus()
    engine = _engine_from_session_factory(session_factory)
    start_mappers()
    _create_schema(engine)
    _repair_project_memberships(engine)
    # Agent 没有 ORM mapper；进程启动时回收上次退出留下的 running 会话与占位。
    recover_agent_turns(session_factory)

    # ---- Access 与用例库 ----
    access = build_access_app(session_factory, publisher)
    project_versions = AccessProjectVersionLookup(access.get_project_version)
    if file_store is None:
        file_store = LocalFileStore(StorageSettings().file_root)
    library = build_library_app(
        session_factory,
        project_versions=project_versions,
        publisher=publisher,
        files=file_store,
    )

    # ---- 任务 ----
    project_configs = AccessProjectConfigLookup(
        access.get_project_config_raw
    )
    planning = build_planning_app(
        session_factory,
        _build_testpoint_catalog(library),
        project_versions,
        project_configs,
        publisher,
    )
    results = build_results_app(
        session_factory, task_lookup=planning.get_task_detail
    )
    analysis_assistant = LLMAnalysisAssistant(llm_client, results, library)
    analysis = build_analysis_app(
        session_factory,
        ResultsAnalysisReader(results, planning.get_task_detail),
        analysis_assistant,
        exporter=LocalAnalysisExporter(ExportSettings().export_root),
        project_names=AccessAnalysisProjectNameReader(access),
        run_assistant=analysis_assistant,
        version_scopes=AnalysisVersionScopeReader(access, library),
    )
    task = TaskApp(planning=planning, results=results, analysis=analysis)

    # ---- 执行器 ----
    execution_store = ExecutionStore(engine)
    execution_store.create_schema()

    if sandbox_factory is None:
        sandbox_factory = _build_sandbox_factory(
            runtime, settings, work_root
        )
    platform = _build_platform_registry(platform, runtime)
    runner = RevisionRunner(
        sandbox_factory,
        platform,
        revision_timeout=settings.revision_timeout,
    )
    executor = Executor(
        store=execution_store,
        task_reader=PlanningTaskReader(planning.get_task_detail),
        testpoint_reader=LibraryRevisionReader(library),
        binding_lookup=project_configs,
        runner=runner,
        publisher=publisher,
        hook_caller=HttpHookCaller(),
        auth_resolver=HttpAuthResolver(),
        lease_seconds=settings.lease_seconds,
        poll_interval=settings.poll_interval,
    )

    # ---- 事件订阅 ----
    _subscribe_handlers(publisher, executor, results)

    # ---- Agent ----
    agent = _build_agent_app(
        session_factory,
        access,
        library,
        planning,
        results,
        executor,
        llm_client,
        llm_config_store,
    )

    return AppContext(
        publisher=publisher,
        auth=auth,
        access=access,
        library=library,
        task=task,
        executor=executor,
        agent=agent,
        purge_project_data=lambda project_id: _purge_project_data(
            engine, project_id
        ),
    )


# ---------------------------------------------------------------------------
# 内部辅助
# ---------------------------------------------------------------------------
def _load_execution_settings() -> tuple[ExecutionSettings, str]:
    settings = ExecutionSettings()
    runtime = settings.runtime.strip().lower()
    if runtime not in ("local", "docker"):
        raise ValueError(
            f"STSD_RUNTIME must be 'local' or 'docker', got {settings.runtime!r}"
        )
    return settings, runtime


def _engine_from_session_factory(
    session_factory: sessionmaker[Session],
) -> Engine:
    bind = session_factory.kw.get('bind')
    if not isinstance(bind, Engine):
        raise TypeError(
            'bootstrap needs a session factory bound to an Engine'
        )
    return bind


def _purge_project_data(engine: Engine, project_id: str) -> None:
    '''删除其他模块按 ``project_id`` 保存的数据。

    Access 的项目行、版本和成员关系由 ``DeleteProject`` 自己删除；这里只
    清理用例库、任务、执行结果、失败研判、Agent 会话和执行队列，避免项目
    删除后留下无法访问的孤儿数据。实现在一个事务内完成。
    '''
    with engine.begin() as connection:
        connection.execute(
            delete(analysis_orm.failure_analyses).where(
                analysis_orm.failure_analyses.c.project_id == project_id
            )
        )
        connection.execute(
            delete(analysis_orm.run_analysis_reports).where(
                analysis_orm.run_analysis_reports.c.project_id == project_id
            )
        )
        task_ids = list(
            connection.scalars(
                select(planning_orm.tasks.c.task_id).where(
                    planning_orm.tasks.c.project_id == project_id
                )
            )
        )
        if task_ids:
            run_ids = select(results_orm.runs.c.run_id).where(
                results_orm.runs.c.task_id.in_(task_ids)
            )
            connection.execute(
                delete(results_orm.run_results).where(
                    results_orm.run_results.c.run_id.in_(run_ids)
                )
            )
            connection.execute(
                delete(results_orm.runs).where(
                    results_orm.runs.c.task_id.in_(task_ids)
                )
            )
            connection.execute(
                delete(planning_orm.task_items).where(
                    planning_orm.task_items.c.task_id.in_(task_ids)
                )
            )
            connection.execute(
                delete(planning_orm.tasks).where(
                    planning_orm.tasks.c.task_id.in_(task_ids)
                )
            )

        session_ids = select(agent_store.agent_sessions.c.session_id).where(
            agent_store.agent_sessions.c.project_id == project_id
        )
        connection.execute(
            delete(agent_store.agent_operations).where(
                agent_store.agent_operations.c.session_id.in_(session_ids)
            )
        )
        connection.execute(
            delete(agent_store.agent_messages).where(
                agent_store.agent_messages.c.session_id.in_(session_ids)
            )
        )
        connection.execute(
            delete(agent_store.agent_sessions).where(
                agent_store.agent_sessions.c.project_id == project_id
            )
        )

        node_ids = select(library_orm.lib_nodes.c.node_id).where(
            library_orm.lib_nodes.c.project_id == project_id
        )
        connection.execute(
            delete(library_orm.testpoint_revisions).where(
                library_orm.testpoint_revisions.c.testpoint_id.in_(node_ids)
            )
        )
        connection.execute(
            delete(library_orm.lib_nodes).where(
                library_orm.lib_nodes.c.project_id == project_id
            )
        )

        connection.execute(
            delete(executor_store.exec_queue).where(
                executor_store.exec_queue.c.project_id == project_id
            )
        )


def _create_schema(engine: Engine) -> None:
    for orm_module in (
        access_orm,
        library_orm,
        planning_orm,
        results_orm,
        analysis_orm,
        agent_store,
    ):
        orm_module.metadata.create_all(engine)
    # 新增列不会由 create_all 补到已有表上，旧库需要显式升级。
    access_orm.upgrade_schema(engine)
    library_orm.upgrade_schema(engine)
    planning_orm.upgrade_schema(engine)
    results_orm.upgrade_schema(engine)
    analysis_orm.upgrade_schema(engine)
    # 新增操作类型后，旧 SQLite 库的 CHECK 约束需要重建表才能接受新 kind。
    agent_store.upgrade_operation_kinds(engine)
    agent_store.upgrade_schema(engine)


def _repair_project_memberships(engine: Engine) -> None:
    '''补齐旧数据中缺失的创建者成员关系；重复执行安全。'''

    with engine.begin() as connection:
        rows = connection.execute(
            select(
                access_orm.projects.c.project_id,
                access_orm.users.c.user_id,
            ).join(
                access_orm.users,
                access_orm.users.c.user_id
                == access_orm.projects.c.created_by,
            )
        ).all()
        for project_id, user_id in rows:
            exists = connection.execute(
                select(access_orm.project_members.c.project_id).where(
                    access_orm.project_members.c.project_id == project_id,
                    access_orm.project_members.c.user_id == user_id,
                )
            ).first()
            if exists is not None:
                continue
            connection.execute(
                insert(access_orm.project_members).values(
                    project_id=project_id,
                    user_id=user_id,
                    added_by=user_id,
                    added_at=datetime.now(timezone.utc),
                )
            )


def _build_testpoint_catalog(library: LibraryApp) -> LibraryTestPointAdapter:
    return LibraryTestPointAdapter(
        lambda testpoint_id, revision_ver: library.get_testpoint_detail(
            GetTestPointDetail(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
            )
        )
    )


def _build_sandbox_factory(
    runtime: str,
    settings: ExecutionSettings,
    work_root: str | Path | None,
) -> SandboxFactory:
    if runtime == "docker":
        from stsd.executor.adapters.sandbox import DockerSandboxFactory

        return DockerSandboxFactory(
            network=settings.docker_network,
            image_prefix=settings.docker_image,
        )
    return LocalSandboxFactory(
        work_root if work_root is not None else settings.work_root
    )


def _build_platform_registry(
    platform: PlatformAdapter | PlatformRegistry | None,
    runtime: str,
) -> PlatformRegistry:
    if platform is None:
        return PlatformRegistry(default_platforms(runtime=runtime))
    if isinstance(platform, PlatformRegistry):
        return platform
    return PlatformRegistry([platform])


def _build_llm(
    llm: LLMClient | None,
) -> tuple[LLMClient, LLMConfigStore]:
    '''构造进程内共享的模型客户端与配置存储。'''

    settings = LLMSettings()
    config_store = LLMConfigStore(
        settings.llm_config_path,
        defaults=LLMConnectionConfig(
            protocol=settings.llm_protocol,
            model=settings.llm_model,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout=settings.llm_timeout,
            max_tokens=settings.llm_max_tokens,
        ),
    )
    return (llm or ConfigurableLLMClient(config_store), config_store)


def _build_agent_app(
    session_factory: sessionmaker[Session],
    access: AccessApp,
    library: LibraryApp,
    planning: PlanningApp,
    results: ResultsApp,
    executor: Executor,
    llm: LLMClient,
    config_store: LLMConfigStore,
) -> AgentApp:
    '''装配 Agent：跨模块端口走集成层，模型连接配置可运行时更新。'''

    runtime = AgentRuntimeSettings()
    deps = AgentDeps(
        projects=AccessProjectContextReader(access),
        library=LibraryAgentReader(library),
        runs=ResultsAgentRunReader(results, planning.get_task_detail),
        writer=LibraryWriterAdapter(library),
        tasks=TaskWriterAdapter(planning),
        llm=llm,
        settings=AgentSettings(
            max_steps=runtime.max_steps,
            inline_reference_limit=runtime.inline_reference_limit,
            docs_char_limit=runtime.docs_char_limit,
            tool_output_char_limit=runtime.tool_output_char_limit,
            stale_turn_seconds=runtime.stale_turn_seconds,
        ),
        trials=TrialRunnerAdapter(executor.exec_testcase_for_test),
        environments=AccessEnvironmentReader(access),
        environment_writer=AccessEnvironmentWriter(access),
    )
    return build_agent_app(session_factory, deps, config_store)


def _subscribe_handlers(
    publisher: EventPublisher,
    executor: Executor,
    results: ResultsApp,
) -> None:
    if not isinstance(publisher, MessageBus):
        return
    publisher.subscribe(
        TaskStarted,
        lambda event: executor.exec_task(event.actor_id, event.task_id),
    )
    publisher.subscribe(
        TaskExecCompleted,
        ResultRecordingSubscriber(results).handle,
    )
