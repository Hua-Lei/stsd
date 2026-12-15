"""规划子模块的领域错误。

每个异常带一个稳定的 ``code``，由以后的入口层按需映射成 HTTP 响应；
这里不关心 HTTP，也不提供序列化方法。错误只表达“规划这份计划时哪里
不成立”，不引用用例库或执行器的异常类型。
"""

from __future__ import annotations


class PlanningError(Exception):
    """规划子模块所有业务错误的基类。"""

    code: str = "PLANNING_ERROR"

    def __init__(self, message: str = "") -> None:
        self.message = message or self.code
        super().__init__(self.message)


class InvalidArgument(PlanningError):
    """参数形状或取值不合法。"""

    code = "INVALID_ARGUMENT"


class TaskNotFound(PlanningError):
    """任务不存在，或不属于当前项目。"""

    code = "TASK_NOT_FOUND"

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"task {task_id!r} not found")


class TaskLocked(PlanningError):
    """对已锁定任务做编辑操作。"""

    code = "TASK_LOCKED"

    def __init__(self, message: str = "task is locked", *, task_id: str | None = None) -> None:
        self.task_id = task_id
        super().__init__(message)


class TaskNotLocked(PlanningError):
    """只有锁定后的任务才能请求执行。"""

    code = "TASK_NOT_LOCKED"

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"task {task_id!r} is not locked")


class EmptyTask(PlanningError):
    """空任务不允许锁定。"""

    code = "EMPTY_TASK"

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"task {task_id!r} has no items")


class DuplicateItem(PlanningError):
    """同一任务内测试点重复。"""

    code = "DUPLICATE"

    def __init__(self, testpoint_id: str) -> None:
        self.testpoint_id = testpoint_id
        super().__init__(f"testpoint {testpoint_id!r} is already in the task")


class ProjectVersionNotFound(PlanningError):
    """指定项目版本不存在。"""

    code = "PROJECT_VERSION_NOT_FOUND"

    def __init__(self, project_id: str, project_version: str) -> None:
        self.project_id = project_id
        self.project_version = project_version
        super().__init__(
            f"project {project_id!r} has no version {project_version!r}"
        )


class EnvironmentNotFound(PlanningError):
    """任务选择或默认回落的环境配置不存在。"""

    code = "ENVIRONMENT_NOT_FOUND"

    def __init__(self, project_id: str, env_id: str) -> None:
        self.project_id = project_id
        self.env_id = env_id
        super().__init__(
            f"environment {env_id!r} not found in project {project_id!r}"
        )


class RevisionNotFound(PlanningError):
    """任务引用的修订不存在，或不再是已冻结修订。"""

    code = "REVISION_NOT_FOUND"

    def __init__(self, testpoint_id: str, revision_ver: int) -> None:
        self.testpoint_id = testpoint_id
        self.revision_ver = revision_ver
        super().__init__(
            f"revision {revision_ver} of testpoint {testpoint_id!r} "
            f"is not available"
        )
