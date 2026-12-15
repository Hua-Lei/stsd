"""规划子模块的用例入口（应用装配）。

对应用外层只暴露 ``command -> 读模型``；工作单元、外部端口和事件发布者
在装配时注入，调用方看不到会话与事务。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session, sessionmaker

from stsd.shared.events import EventPublisher, NullPublisher

from .command import (
    AddItems,
    CreateTask,
    GetTask,
    ListTasks,
    LockTask,
    RemoveItems,
    RenameTask,
    SetTaskEnvironment,
    StartTask,
)
from .ports import ProjectConfigLookup, ProjectVersionLookup, TestPointCatalog
from .service_layer import service
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .service_layer.views import (
    AddItemsResult,
    CreateTaskResult,
    LockTaskResult,
    RemoveItemsResult,
    RenameTaskResult,
    SetTaskEnvironmentResult,
    StartTaskResult,
    TaskSummary,
    TaskView,
)

CommandT = TypeVar("CommandT")
ResultT = TypeVar("ResultT")


@dataclass(frozen=True)
class PlanningApp:
    """规划子模块的用例入口：每个字段只接收一个命令/请求对象。"""

    create_task: Callable[[CreateTask], CreateTaskResult]
    rename_task: Callable[[RenameTask], RenameTaskResult]
    set_task_environment: Callable[
        [SetTaskEnvironment], SetTaskEnvironmentResult
    ]
    add_items: Callable[[AddItems], AddItemsResult]
    remove_items: Callable[[RemoveItems], RemoveItemsResult]
    lock_task: Callable[[LockTask], LockTaskResult]
    start_task: Callable[[StartTask], StartTaskResult]
    get_task: Callable[[GetTask], TaskView]
    list_tasks: Callable[[ListTasks], list[TaskSummary]]
    get_task_detail: Callable[[str], TaskView | None]


def build_planning_app(
    session_factory: sessionmaker[Session],
    testpoints: TestPointCatalog,
    project_versions: ProjectVersionLookup,
    project_configs: ProjectConfigLookup,
    publisher: EventPublisher | None = None,
) -> PlanningApp:
    """把规划的用例绑定成 ``command -> 冻结数据类`` 的可调用对象。"""

    publisher = publisher or NullPublisher()

    def new_uow(project_id: str | None) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory, project_id, testpoints)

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

    def bind_with_publisher(
        use_case: Callable[
            [AbstractUnitOfWork, EventPublisher, CommandT], ResultT
        ],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(command.project_id), publisher, command)

        return bound

    def lock_task(
        command: LockTask,
    ) -> LockTaskResult:
        return service.lock_task(
            new_uow(command.project_id),
            project_configs,
            command,
        )

    def read_detail(task_id: str) -> TaskView | None:
        return service.get_task_detail(new_uow(None), task_id)

    return PlanningApp(
        create_task=bind_with_project_versions(service.create_task),
        rename_task=bind(service.rename_task),
        set_task_environment=bind(service.set_task_environment),
        add_items=bind(service.add_items),
        remove_items=bind(service.remove_items),
        lock_task=lock_task,
        start_task=bind_with_publisher(service.start_task),
        get_task=bind(service.get_task),
        list_tasks=bind(service.list_tasks),
        get_task_detail=read_detail,
    )
