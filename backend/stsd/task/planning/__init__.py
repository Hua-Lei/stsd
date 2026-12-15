"""任务计划子模块。

管理一份任务里按顺序引用的测试点修订：DRAFT → LOCKED，锁定后条目不可变。
它只依赖 ``ProjectVersionLookup`` 与 ``TestPointCatalog`` 两个只读端口，
不读实现正文、不登记执行、不查询结果。
"""

from .app import PlanningApp, build_planning_app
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
from .domain.errors import (
    DuplicateItem,
    EmptyTask,
    EnvironmentNotFound,
    InvalidArgument,
    PlanningError,
    ProjectVersionNotFound,
    RevisionNotFound,
    TaskLocked,
    TaskNotFound,
    TaskNotLocked,
)
from .domain.model import Status, Task, TaskItem
from .ports import (
    FrozenRevision,
    ProjectConfigLookup,
    ProjectVersionLookup,
    RevisionKey,
    TestPointCatalog,
)
from .service_layer.service import (
    add_items,
    create_task,
    get_task,
    get_task_detail,
    list_tasks,
    lock_task,
    remove_items,
    rename_task,
    set_task_environment,
    start_task,
)
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .service_layer.views import (
    AddItemsResult,
    CreateTaskResult,
    LockTaskResult,
    RejectedItem,
    RemoveItemsResult,
    RenameTaskResult,
    SetTaskEnvironmentResult,
    StartTaskResult,
    TaskItemView,
    TaskSummary,
    TaskView,
)

__all__ = [
    "AbstractUnitOfWork",
    "AddItems",
    "AddItemsResult",
    "CreateTask",
    "CreateTaskResult",
    "DuplicateItem",
    "EmptyTask",
    "EnvironmentNotFound",
    "FrozenRevision",
    "GetTask",
    "InvalidArgument",
    "ListTasks",
    "LockTask",
    "LockTaskResult",
    "PlanningApp",
    "PlanningError",
    "ProjectConfigLookup",
    "ProjectVersionLookup",
    "ProjectVersionNotFound",
    "RejectedItem",
    "RemoveItems",
    "RemoveItemsResult",
    "RenameTask",
    "RenameTaskResult",
    "RevisionKey",
    "RevisionNotFound",
    "SetTaskEnvironment",
    "SetTaskEnvironmentResult",
    "SqlAlchemyUnitOfWork",
    "StartTask",
    "StartTaskResult",
    "Status",
    "Task",
    "TaskItem",
    "TaskItemView",
    "TaskLocked",
    "TaskNotFound",
    "TaskNotLocked",
    "TaskSummary",
    "TaskView",
    "TestPointCatalog",
    "add_items",
    "build_planning_app",
    "create_task",
    "get_task",
    "get_task_detail",
    "list_tasks",
    "lock_task",
    "remove_items",
    "rename_task",
    "set_task_environment",
    "start_task",
]
