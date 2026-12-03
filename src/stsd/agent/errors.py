'''Agent 模块的错误（纯数据，不依赖任何 I/O）。

``code`` 是稳定的错误标识，供入口层映射成 HTTP 响应；``message`` 面向开发者，
包含定位问题所需的标识。对模型工具失败的折叠见 ``ToolFailure``。
'''

from __future__ import annotations


class AgentError(Exception):
    '''Agent 所有业务错误的基类。'''

    code: str = 'AGENT_ERROR'

    def __init__(self, message: str = '') -> None:
        self.message = message or self.code
        super().__init__(self.message)


class InvalidArgument(AgentError):
    '''入参为空、上下文引用格式不合法。'''

    code = 'INVALID_ARGUMENT'


class ProjectNotFound(AgentError):
    '''会话所属项目不存在。'''

    code = 'PROJECT_NOT_FOUND'

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        super().__init__(f'project {project_id!r} not found')


class SessionNotFound(AgentError):
    '''会话不存在，或不属于当前操作者。'''

    code = 'SESSION_NOT_FOUND'

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(f'session {session_id!r} not found')


class SessionBusy(AgentError):
    '''会话正处于 running 状态，拒绝并发写请求。'''

    code = 'SESSION_BUSY'

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(f'session {session_id!r} is running')


class OperationNotFound(AgentError):
    '''操作不存在，或不属于当前操作者的会话。'''

    code = 'OPERATION_NOT_FOUND'

    def __init__(self, operation_id: str) -> None:
        self.operation_id = operation_id
        super().__init__(f'operation {operation_id!r} not found')


class OperationNotPending(AgentError):
    '''对已处理（approved 或 discarded）的操作再次审批或丢弃。'''

    code = 'OPERATION_NOT_PENDING'

    def __init__(self, operation_id: str) -> None:
        self.operation_id = operation_id
        super().__init__(f'operation {operation_id!r} is not pending')


class LLMProviderError(AgentError):
    '''上游模型调用超时或不可用。'''

    code = 'LLM_PROVIDER_ERROR'


# --- 上下文引用指向的实体不存在或跨项目 -------------------------------
class ProjectVersionNotFound(AgentError):
    code = 'PROJECT_VERSION_NOT_FOUND'

    def __init__(self, project_id: str, proj_ver: str) -> None:
        self.project_id = project_id
        self.proj_ver = proj_ver
        super().__init__(
            f'project {project_id!r} has no version {proj_ver!r}'
        )


class SectionNotFound(AgentError):
    code = 'SECTION_NOT_FOUND'

    def __init__(self, section_id: str) -> None:
        self.section_id = section_id
        super().__init__(f'section {section_id!r} not found')


class TestPointNotFound(AgentError):
    code = 'TESTPOINT_NOT_FOUND'

    def __init__(self, testpoint_id: str) -> None:
        self.testpoint_id = testpoint_id
        super().__init__(f'testpoint {testpoint_id!r} not found')


class RevisionNotFound(AgentError):
    code = 'REVISION_NOT_FOUND'

    def __init__(self, testpoint_id: str, revision_ver: int) -> None:
        self.testpoint_id = testpoint_id
        self.revision_ver = revision_ver
        super().__init__(
            f'testpoint {testpoint_id!r} has no revision {revision_ver}'
        )


class RunNotFound(AgentError):
    code = 'RUN_NOT_FOUND'

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        super().__init__(f'run {run_id!r} not found')


class ToolFailure(Exception):
    '''端口实现把对方模块的业务错误折叠成这个异常。

    它不表示 Agent 请求失败：工具层把它写成 tool 消息交回模型；审批路径上
    它被记为该操作的业务冲突，会话继续。``code`` 取对方模块的稳定错误码。
    '''

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message or code
        super().__init__(f'{code}: {self.message}')
