'''Agent 试跑端口的执行器适配。

执行器用异常类型区分失败原因，不维护错误码目录；端口要求稳定的错误码，
这里按类型映射。所有 ``ExecError`` 都折叠成 ``ToolFailure``，试跑失败因此
可以作为工具结果交回模型，而不是让会话中断。
'''

from __future__ import annotations

from collections.abc import Callable

from stsd.agent.errors import ToolFailure
from stsd.agent.ports import TrialRunner
from stsd.agent.records import TrialOutcome
from stsd.executor import (
    BindingUnavailable,
    EnvironmentBuildFailed,
    ExecError,
    ExecutionTimeout,
    ImplementationMissing,
    InvalidArgument,
    PlatformNotSupported,
    RevisionNotFound,
    RevisionNotFrozen,
    RevisionOutcome,
    SandboxBroken,
    TaskNotFound,
)

_EXEC_ERROR_CODES: tuple[tuple[type[ExecError], str], ...] = (
    (InvalidArgument, 'INVALID_ARGUMENT'),
    (TaskNotFound, 'TASK_NOT_FOUND'),
    (RevisionNotFound, 'REVISION_NOT_FOUND'),
    (RevisionNotFrozen, 'REVISION_NOT_FROZEN'),
    (ImplementationMissing, 'IMPLEMENTATION_REQUIRED'),
    (BindingUnavailable, 'BINDING_UNAVAILABLE'),
    (PlatformNotSupported, 'PLATFORM_NOT_SUPPORTED'),
    (EnvironmentBuildFailed, 'ENVIRONMENT_BUILD_FAILED'),
    (SandboxBroken, 'SANDBOX_BROKEN'),
    (ExecutionTimeout, 'EXECUTION_TIMEOUT'),
)


class TrialRunnerAdapter(TrialRunner):
    '''用执行器的 ``exec_testcase_for_test`` 实现 ``TrialRunner``。'''

    def __init__(
        self,
        exec_testcase_for_test: Callable[..., RevisionOutcome],
    ) -> None:
        self._exec_testcase_for_test = exec_testcase_for_test

    def run_trial(
        self,
        actor_id: str,
        testpoint_id: str,
        revision_ver: int,
        env_id: str | None = None,
    ) -> TrialOutcome:
        try:
            if env_id is None:
                outcome = self._exec_testcase_for_test(
                    actor_id, testpoint_id, revision_ver
                )
            else:
                outcome = self._exec_testcase_for_test(
                    actor_id, testpoint_id, revision_ver, env_id
                )
        except ExecError as exc:
            raise ToolFailure(_error_code(exc), str(exc)) from exc
        return TrialOutcome(
            status=outcome.status,
            output=outcome.output,
            duration_ms=outcome.duration_ms,
        )


def _error_code(exc: ExecError) -> str:
    for error_type, code in _EXEC_ERROR_CODES:
        if isinstance(exc, error_type):
            return code
    return 'EXECUTION_ERROR'
