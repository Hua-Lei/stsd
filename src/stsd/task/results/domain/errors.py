"""结果子模块的领域错误。"""

from __future__ import annotations


class ResultError(Exception):
    """结果子模块所有业务错误的基类。"""

    code: str = "RESULT_ERROR"

    def __init__(self, message: str = "") -> None:
        self.message = message or self.code
        super().__init__(self.message)


class InvalidArgument(ResultError):
    code = "INVALID_ARGUMENT"


class InvalidEvent(ResultError):
    """事件载荷不满足结果模块能保存的最小形状。"""

    code = "INVALID_EVENT"


class RunNotFound(ResultError):
    code = "RUN_NOT_FOUND"

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        super().__init__(f"run {run_id!r} not found")
