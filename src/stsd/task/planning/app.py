"""任务清单的用例入口（应用装配）。

模块门面里的服务函数形状是 ``(uow, command)``，工作单元和外部端口由调用方
提供，供模块内测试和组合使用。本文件把基础设施装配进来，对应用外层只暴露
``command -> 读模型``：

- 工作单元在每次调用时新建，事务边界仍由服务层的 ``with uow`` 决定；
- ``TestPointLibraryPort`` / ``RunHistoryPort`` 在装配时注入，调用方看不到适配器。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from sqlalchemy.orm import Session, sessionmaker

from .command import (
    AddItems,
    CopyTask,
    CreateTask,
    ExportTestPoints,
    GetTask,
    ListTasks,
    LockTask,
    PreviewTask,
    RemoveItems,
    RenameTask,
    StartTask,
)
from .service_layer.views import (
    AddItemsResult,
    CopyTaskResult,
    CreateTaskResult,
    LockTaskResult,
    RemoveItemsResult,
    RenameTaskResult,
    StartTaskResult,
    TaskDetail,
    TaskPreview,
    TaskSummary,
)
from .ports import (
    ExecutionLedgerPort,
    ProjectVersionLookup,
    RunHistoryPort,
    TestPointLibraryPort,
)
from .service_layer.service import (
    add_items,
    copy_task,
    create_task,
    export_testpoints,
    get_task,
    list_tasks,
    lock_task,
    preview_task,
    remove_items,
    rename_task,
    start_task,
)
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from stsd.shared.events import EventPublisher

CommandT = TypeVar("CommandT")
ResultT = TypeVar("ResultT")


@dataclass(frozen=True)
class PlanningApp:
    """任务清单的用例入口：每个字段只接收一个命令/请求对象。"""

    create_task: Callable[[CreateTask], CreateTaskResult]
    copy_task: Callable[[CopyTask], CopyTaskResult]
    lock_task: Callable[[LockTask], LockTaskResult]
    start_task: Callable[[StartTask], StartTaskResult]
    add_items: Callable[[AddItems], AddItemsResult]
    remove_items: Callable[[RemoveItems], RemoveItemsResult]
    rename_task: Callable[[RenameTask], RenameTaskResult]
    get_task: Callable[[GetTask], TaskDetail]
    preview_task: Callable[[PreviewTask], TaskPreview]
    list_tasks: Callable[[ListTasks], list[TaskSummary]]
    export_testpoints: Callable[[ExportTestPoints], list[Any]]


def build_planning_app(
    session_factory: sessionmaker[Session],
    testpoints: TestPointLibraryPort,
    project_versions: ProjectVersionLookup,
    history: RunHistoryPort | None = None,
    *,
    executions: Any = None,
    ledger: ExecutionLedgerPort,
    publisher: EventPublisher,
) -> PlanningApp:
    """把任务清单的用例绑定成 ``command -> 冻结数据类`` 的可调用对象。

    应用不绑定项目；每个命令携带 ``project_id``，工作单元按命令创建。
    ``executions`` 是派生执行状态的只读端口；``ledger`` 是发起执行的登记
    端口；``publisher`` 是事件发布端口。三者都由组合根注入。
    """

    def new_uow(project_id: str) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(
            session_factory,
            project_id,
            testpoints,
            history,
            executions=executions,
        )

    def bind(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(command.project_id), command)

        return bound

    def bind_with_project_versions(
        use_case: Callable[
            [AbstractUnitOfWork, ProjectVersionLookup, CommandT], ResultT
        ],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(
                new_uow(command.project_id), project_versions, command
            )

        return bound

    def bind_start_task(
        use_case: Callable[
            [AbstractUnitOfWork, ExecutionLedgerPort, EventPublisher, CommandT],
            ResultT,
        ],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(
                new_uow(command.project_id), ledger, publisher, command
            )

        return bound

    return PlanningApp(
        create_task=bind_with_project_versions(create_task),
        copy_task=bind_with_project_versions(copy_task),
        lock_task=bind(lock_task),
        start_task=bind_start_task(start_task),
        add_items=bind(add_items),
        remove_items=bind(remove_items),
        rename_task=bind(rename_task),
        get_task=bind(get_task),
        preview_task=bind(preview_task),
        list_tasks=bind(list_tasks),
        export_testpoints=bind(export_testpoints),
    )
