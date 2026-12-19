'''Agent 的用例入口（应用装配）。

``AgentService`` 的每个方法只接收一个命令/请求对象；本文件把它们装配成
``AgentApp`` 门面，调用方看不到 ``AgentStore``、上下文装配器、循环引擎与
工作单元。
'''

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from stsd.agent.adapters.config import LLMConfigStore, LLMConnectionConfig
from stsd.agent.command import (
    CancelSession,
    Chat,
    GetLLMConfig,
    GetSession,
    GetSessionProject,
    ListSessions,
    ResolveOperations,
    StartSession,
    UpdateLLMConfig,
)
from stsd.agent.deps import AgentDeps
from stsd.agent.service import AgentService, SessionTurn
from stsd.agent.store import AgentStore
from stsd.agent.views import (
    LLMConfigView,
    SessionSummary,
    SessionView,
    llm_config_view,
)


@dataclass(frozen=True)
class AgentApp:
    '''Agent 的用例入口：每个字段只接收一个命令/请求对象。'''

    start_session: Callable[[StartSession], SessionView]
    start_session_stream: Callable[[StartSession], SessionTurn]
    chat: Callable[[Chat], SessionView]
    chat_stream: Callable[[Chat], SessionTurn]
    resolve_operations: Callable[[ResolveOperations], SessionView]
    resolve_operations_stream: Callable[
        [ResolveOperations], SessionTurn
    ]
    get_session: Callable[[GetSession], SessionView]
    cancel_session: Callable[[CancelSession], SessionView]
    session_project_id: Callable[[GetSessionProject], str | None]
    list_sessions: Callable[[ListSessions], list[SessionSummary]]
    get_llm_config: Callable[[GetLLMConfig], LLMConfigView]
    update_llm_config: Callable[[UpdateLLMConfig], LLMConfigView]


def build_agent_app(
    session_factory: sessionmaker[Session],
    deps: AgentDeps,
    llm_config: LLMConfigStore | None = None,
) -> AgentApp:
    '''装配存储、上下文装配器、循环引擎与审批服务，返回命令门面。'''

    store = AgentStore(session_factory)
    service = AgentService(deps, store)
    config_store = llm_config or LLMConfigStore()

    def get_llm_config(command: GetLLMConfig) -> LLMConfigView:
        return llm_config_view(
            config_store.read(command.project_id, command.actor_id),
            project_id=command.project_id,
        )

    def update_llm_config(command: UpdateLLMConfig) -> LLMConfigView:
        current = config_store.read(command.project_id, command.actor_id)
        updated = config_store.update(
            command.project_id,
            command.actor_id,
            LLMConnectionConfig(
                protocol=command.protocol,
                model=command.model,
                base_url=command.base_url,
                api_key=(
                    current.api_key
                    if command.api_key is None
                    else command.api_key
                ),
                timeout=(
                    current.timeout
                    if command.timeout is None
                    else command.timeout
                ),
                max_tokens=(
                    current.max_tokens
                    if command.max_tokens is None
                    else command.max_tokens
                ),
            ),
        )
        return llm_config_view(updated, project_id=command.project_id)

    return AgentApp(
        start_session=service.start_session,
        start_session_stream=service.start_session_stream,
        chat=service.chat,
        chat_stream=service.chat_stream,
        resolve_operations=service.resolve_operations,
        resolve_operations_stream=service.resolve_operations_stream,
        get_session=service.get_session,
        cancel_session=service.cancel_session,
        session_project_id=service.session_project_id,
        list_sessions=service.list_sessions,
        get_llm_config=get_llm_config,
        update_llm_config=update_llm_config,
    )
