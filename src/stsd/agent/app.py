'''Agent 的用例入口（应用装配）。

``AgentService`` 的每个方法只接收一个命令/请求对象；本文件把它们装配成
``AgentApp`` 门面，调用方看不到 ``AgentStore``、上下文装配器、循环引擎与
工作单元。
'''

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from stsd.agent.command import (
    ApproveOperation,
    Chat,
    DiscardOperation,
    GetSession,
    ListSessions,
    StartSession,
)
from stsd.agent.deps import AgentDeps
from stsd.agent.service import AgentService, SessionTurn
from stsd.agent.store import AgentStore
from stsd.agent.views import SessionSummary, SessionView


@dataclass(frozen=True)
class AgentApp:
    '''Agent 的用例入口：每个字段只接收一个命令/请求对象。'''

    start_session: Callable[[StartSession], SessionView]
    start_session_stream: Callable[[StartSession], SessionTurn]
    chat: Callable[[Chat], SessionView]
    chat_stream: Callable[[Chat], SessionTurn]
    approve_operation: Callable[[ApproveOperation], SessionView]
    approve_operation_stream: Callable[[ApproveOperation], SessionTurn]
    discard_operation: Callable[[DiscardOperation], SessionView]
    discard_operation_stream: Callable[[DiscardOperation], SessionTurn]
    get_session: Callable[[GetSession], SessionView]
    list_sessions: Callable[[ListSessions], list[SessionSummary]]


def build_agent_app(
    session_factory: sessionmaker[Session],
    deps: AgentDeps,
) -> AgentApp:
    '''装配存储、上下文装配器、循环引擎与审批服务，返回命令门面。'''

    store = AgentStore(session_factory)
    service = AgentService(deps, store)
    return AgentApp(
        start_session=service.start_session,
        start_session_stream=service.start_session_stream,
        chat=service.chat,
        chat_stream=service.chat_stream,
        approve_operation=service.approve_operation,
        approve_operation_stream=service.approve_operation_stream,
        discard_operation=service.discard_operation,
        discard_operation_stream=service.discard_operation_stream,
        get_session=service.get_session,
        list_sessions=service.list_sessions,
    )
