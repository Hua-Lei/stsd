'''Agent 模块。

管理项目内的 AI 会话与变更审批：围绕项目文档、用例树与执行结果进行多轮
工具调用，把对用例库的写意图拦截为待审批操作（``Operation``），经人工
同意后才写入用例库。

内部模块：

* ``state.py``：纯内存会话状态机，校验状态转移并产出不可变变更指令；
* ``tools/``：按领域拆分的自描述工具注册表包，读工具自动执行、写工具拦截待审批；
* ``context.py``：三层上下文装配与发往模型的消息拼装；
* ``engine.py``：最多 ``max_steps`` 步的流式推理与工具拦截循环；
* ``store.py``：SQLAlchemy Core 短事务存储（acquire/complete/abort turn）；
* ``service.py`` / ``app.py``：用例服务与命令门面。

会话状态机、工具目录、上下文装配与 SSE 协议见 ``docs/modules/agent/``。
'''

from stsd.agent.app import AgentApp, build_agent_app
from stsd.agent.command import (
    CancelSession,
    Chat,
    DecisionAction,
    GetLLMConfig,
    GetSession,
    GetSessionProject,
    ListSessions,
    OperationDecision,
    ResolveOperations,
    StartSession,
    UpdateLLMConfig,
)
from stsd.agent.deps import AgentDeps, AgentSettings
from stsd.agent.engine import MAX_STEPS_MESSAGE
from stsd.agent.errors import (
    AgentError,
    InvalidArgument,
    LLMProviderError,
    OperationNotFound,
    OperationNotPending,
    ProjectNotFound,
    ProjectVersionNotFound,
    RevisionNotFound,
    RunNotFound,
    SectionNotFound,
    SessionBusy,
    SessionNotFound,
    TestPointNotFound,
    ToolFailure,
)
from stsd.agent.events import (
    AgentEvent,
    MessageDelta,
    OperationCreated,
    SessionStarted,
    ThinkingDelta,
    ToolCallNotice,
    TurnDone,
    TurnFailed,
)
from stsd.agent.ports import (
    EnvironmentReader,
    EnvironmentWriter,
    LLMClient,
    LLMCompleted,
    LLMRequest,
    LLMToolCall,
    LLMToolSpec,
)
from stsd.agent.service import AgentService, SessionTurn, raise_turn_failure
from stsd.agent.state import ContextReference, SessionStatus
from stsd.agent.views import (
    LLMConfigView,
    MessageView,
    OperationView,
    SessionSummary,
    SessionView,
    ToolCallView,
)

__all__ = [
    'MAX_STEPS_MESSAGE',
    'AgentApp',
    'AgentDeps',
    'AgentError',
    'AgentEvent',
    'AgentService',
    'AgentSettings',
    'CancelSession',
    'Chat',
    'ContextReference',
    'DecisionAction',
    'EnvironmentReader',
    'EnvironmentWriter',
    'GetLLMConfig',
    'GetSession',
    'GetSessionProject',
    'InvalidArgument',
    'LLMClient',
    'LLMCompleted',
    'LLMConfigView',
    'LLMProviderError',
    'LLMRequest',
    'LLMToolCall',
    'LLMToolSpec',
    'ListSessions',
    'MessageDelta',
    'MessageView',
    'OperationCreated',
    'OperationDecision',
    'OperationNotFound',
    'OperationNotPending',
    'OperationView',
    'ProjectNotFound',
    'ProjectVersionNotFound',
    'ResolveOperations',
    'RevisionNotFound',
    'RunNotFound',
    'SectionNotFound',
    'SessionBusy',
    'SessionNotFound',
    'SessionStarted',
    'SessionStatus',
    'SessionSummary',
    'SessionTurn',
    'SessionView',
    'StartSession',
    'TestPointNotFound',
    'ThinkingDelta',
    'ToolCallNotice',
    'ToolCallView',
    'ToolFailure',
    'TurnDone',
    'TurnFailed',
    'UpdateLLMConfig',
    'build_agent_app',
    'raise_turn_failure',
]
