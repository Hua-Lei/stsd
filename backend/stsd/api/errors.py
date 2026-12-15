'''HTTP 入口层的错误映射。

业务模块只给稳定的 ``code``，执行器只给异常类型；这里把二者翻译成 HTTP
状态码与统一的错误响应。业务模块不反向依赖本文件。
'''

from __future__ import annotations

import logging
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from stsd.access import AccessError
from stsd.agent.errors import AgentError
from stsd.executor import ExecError
from stsd.executor import errors as exec_errors
from stsd.library import LibraryError
from stsd.task.analysis import AnalysisError
from stsd.task.planning import PlanningError
from stsd.task.results import ResultError

logger = logging.getLogger(__name__)

_ERROR_CODE_CONFLICT = frozenset(
    {
        'ANALYSIS_CONFIRMED',
        'DUPLICATE',
        'DUPLICATE_ANALYSIS',
        'DUPLICATE_ENVIRONMENT',
        'DUPLICATE_PROJECT_VERSION',
        'DUPLICATE_VERIFICATION',
        'DUPLICATE_USER_EMAIL',
        'EMPTY_TASK',
        'NODE_DELETED',
        'OPERATION_NOT_PENDING',
        'REVISION_CONFLICT',
        'REVISION_FROZEN',
        'RESULT_NOT_TRIAGEABLE',
        'SESSION_BUSY',
        'TASK_LOCKED',
        'TASK_NOT_EXECUTABLE',
        'TASK_NOT_LOCKED',
        'TRIAGE_INCOMPLETE',
    }
)
_ERROR_CODE_INVALID = frozenset(
    {
        'ACTOR_REQUIRED',
        'DEFECT_REPORT_INCOMPLETE',
        'INVALID_ARGUMENT',
        'INVALID_EVENT',
        'INVALID_IMPLEMENTATION',
        'NOT_A_DEFECT',
        'NOT_A_SECTION',
        'NOT_A_TESTPOINT',
    }
)
_ERROR_CODE_SERVER = frozenset(
    {
        'EXPORT_FAILED',
        'IMPLEMENTATION_FILE_MISSING',
        'IMPLEMENTATION_STORAGE_ERROR',
        'LLM_PROVIDER_ERROR',
        'MODEL_ASSIST_FAILED',
    }
)
_ERROR_CODE_UNAUTHORIZED = frozenset({'INVALID_CREDENTIALS'})

_EXEC_ERRORS: tuple[tuple[type[ExecError], int, str], ...] = (
    (exec_errors.TaskNotFound, 404, 'TASK_NOT_FOUND'),
    (exec_errors.ExecutionNotFound, 404, 'EXECUTION_NOT_FOUND'),
    (exec_errors.TaskNotExecutable, 409, 'TASK_NOT_EXECUTABLE'),
    (exec_errors.RevisionNotFound, 404, 'REVISION_NOT_FOUND'),
    (exec_errors.RevisionNotFrozen, 409, 'REVISION_NOT_FROZEN'),
    (exec_errors.ImplementationMissing, 422, 'IMPLEMENTATION_REQUIRED'),
    (exec_errors.BindingUnavailable, 422, 'BINDING_UNAVAILABLE'),
    (exec_errors.PlatformNotSupported, 422, 'PLATFORM_NOT_SUPPORTED'),
    (exec_errors.EnvironmentBuildFailed, 500, 'ENVIRONMENT_BUILD_FAILED'),
    (exec_errors.SandboxBroken, 500, 'SANDBOX_BROKEN'),
    (exec_errors.ExecutionTimeout, 500, 'EXECUTION_TIMEOUT'),
    (exec_errors.InvalidArgument, 422, 'INVALID_ARGUMENT'),
)


class ApiError(Exception):
    '''入口层自己产生的错误，例如缺少操作者。'''

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def install_error_handlers(app: FastAPI) -> None:
    '''把所有可预期的失败收敛成 ``{"error": {...}}``。'''

    for error_type in (
        AccessError,
        AgentError,
        AnalysisError,
        LibraryError,
        PlanningError,
        ResultError,
    ):
        app.add_exception_handler(error_type, _handle_business_error)
    app.add_exception_handler(ExecError, _handle_exec_error)
    app.add_exception_handler(ApiError, _handle_api_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)
    app.add_exception_handler(Exception, _handle_unexpected_error)


async def _handle_business_error(
    request: Request, exc: Exception
) -> JSONResponse:
    code = getattr(exc, 'code', 'INTERNAL_ERROR')
    message = getattr(exc, 'message', None) or str(exc) or code
    return _error_response(_status_for_code(code), code, message)


async def _handle_exec_error(
    request: Request, exc: ExecError
) -> JSONResponse:
    for error_type, status_code, code in _EXEC_ERRORS:
        if isinstance(exc, error_type):
            return _error_response(status_code, code, str(exc))
    return _error_response(500, 'EXECUTION_ERROR', str(exc))


async def _handle_api_error(
    request: Request, exc: ApiError
) -> JSONResponse:
    return _error_response(exc.status_code, exc.code, exc.message)


async def _handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = []
    for error in exc.errors():
        location = '.'.join(str(part) for part in error.get('loc', ()))
        message = error.get('msg', 'invalid value')
        details.append(f'{location}: {message}' if location else message)
    return _error_response(
        422, 'INVALID_ARGUMENT', '; '.join(details) or 'invalid request'
    )


async def _handle_http_error(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    code = (
        'NOT_FOUND'
        if exc.status_code == 404
        else 'METHOD_NOT_ALLOWED'
        if exc.status_code == 405
        else 'HTTP_ERROR'
    )
    message = (
        exc.detail
        if isinstance(exc.detail, str)
        else 'request failed'
    )
    return _error_response(
        exc.status_code, code, message, headers=exc.headers
    )


async def _handle_unexpected_error(
    request: Request, exc: Exception
) -> JSONResponse:
    logger.error(
        'unhandled error while serving %s %s',
        request.method,
        request.url.path,
        exc_info=exc,
    )
    return _error_response(500, 'INTERNAL_ERROR', 'internal server error')


def _status_for_code(code: str) -> int:
    if code.endswith('_NOT_FOUND'):
        return 404
    if code in _ERROR_CODE_UNAUTHORIZED:
        return 401
    if code in _ERROR_CODE_CONFLICT:
        return 409
    if code in _ERROR_CODE_INVALID:
        return 422
    if code in _ERROR_CODE_SERVER:
        return 500
    return 400


def _error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={'error': {'code': code, 'message': message}},
        headers=headers,
    )
