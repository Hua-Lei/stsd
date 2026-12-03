'''Agent 的 HTTP 路由。

生成类写操作以 SSE 流返回：流开启前的业务错误交给全局错误处理器，流开启后
把服务层事件翻译成 ``docs/modules/agent/stream.md`` 规定的帧；迭代中途的
异常收敛成一条 ``error`` 帧再结束，避免半截流挂起。
'''

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Iterator
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from stsd.agent.command import (
    ApproveOperation,
    Chat,
    DiscardOperation,
    GetSession,
    ListSessions,
    StartSession,
)
from stsd.agent.errors import AgentError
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
from stsd.agent.state import ContextReference
from stsd.agent.views import SessionSummary, SessionView
from stsd.api.deps import ActorDep, ContextDep
from stsd.api.schemas import (
    ERROR_RESPONSES,
    ChatRequest,
    ContextReferenceRequest,
    StartSessionRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix='/api', tags=['agent'], responses=ERROR_RESPONSES
)

SSE_MEDIA_TYPE = 'text/event-stream; charset=utf-8'
SSE_HEADERS = {
    'Cache-Control': 'no-cache',
    'X-Accel-Buffering': 'no',
}


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@router.post('/projects/{project_id}/agent/sessions')
def start_session(
    project_id: str,
    payload: StartSessionRequest,
    context: ContextDep,
    actor: ActorDep,
) -> StreamingResponse:
    turn = context.agent.start_session_stream(
        StartSession(
            actor_id=actor,
            project_id=project_id,
            prompt=payload.prompt,
            references=_references(payload.references),
        )
    )
    return _sse_response(turn.events)


@router.post('/agent/sessions/{session_id}/chat')
def chat(
    session_id: str,
    payload: ChatRequest,
    context: ContextDep,
    actor: ActorDep,
) -> StreamingResponse:
    turn = context.agent.chat_stream(
        Chat(
            actor_id=actor,
            session_id=session_id,
            prompt=payload.prompt,
            references=_references(payload.references),
        )
    )
    return _sse_response(turn.events)


@router.get('/agent/sessions/{session_id}')
def get_session(
    session_id: str, context: ContextDep, actor: ActorDep
) -> SessionView:
    return context.agent.get_session(
        GetSession(actor_id=actor, session_id=session_id)
    )


@router.get('/projects/{project_id}/agent/sessions')
def list_sessions(
    project_id: str, context: ContextDep, actor: ActorDep
) -> list[SessionSummary]:
    return context.agent.list_sessions(
        ListSessions(actor_id=actor, project_id=project_id)
    )


@router.post('/agent/operations/{operation_id}/approve')
def approve_operation(
    operation_id: str, context: ContextDep, actor: ActorDep
) -> StreamingResponse:
    '''审批同意后直接返回 SSE 流，推送工具回执之后的续跑事件。'''

    turn = context.agent.approve_operation_stream(
        ApproveOperation(actor_id=actor, operation_id=operation_id)
    )
    return _sse_response(turn.events)


@router.post('/agent/operations/{operation_id}/discard')
def discard_operation(
    operation_id: str, context: ContextDep, actor: ActorDep
) -> StreamingResponse:
    '''放弃操作后同样以 SSE 流推送后续模型输出。'''

    turn = context.agent.discard_operation_stream(
        DiscardOperation(actor_id=actor, operation_id=operation_id)
    )
    return _sse_response(turn.events)


# ---------------------------------------------------------------------------
# 输入翻译
# ---------------------------------------------------------------------------
def _references(
    references: list[ContextReferenceRequest],
) -> list[ContextReference]:
    return [
        ContextReference(
            kind=reference.kind,
            target_id=reference.target_id,
            revision_ver=reference.revision_ver,
        )
        for reference in references
    ]


# ---------------------------------------------------------------------------
# SSE 帧
# ---------------------------------------------------------------------------
def _sse_response(events: Iterable[AgentEvent]) -> StreamingResponse:
    return StreamingResponse(
        _stream(events), media_type=SSE_MEDIA_TYPE, headers=SSE_HEADERS
    )


def _stream(events: Iterable[AgentEvent]) -> Iterator[str]:
    try:
        for event in events:
            yield _frame(event)
    except AgentError as exc:
        logger.warning('agent stream failed with %s', exc.code)
        yield _error_frame(exc.code, exc.message)
    except Exception:
        logger.exception('agent stream crashed')
        yield _error_frame('INTERNAL_ERROR', 'internal server error')


def _frame(event: AgentEvent) -> str:
    name, data = _frame_payload(event)
    return f'event: {name}\ndata: {_json(data)}\n\n'


def _error_frame(code: str, message: str) -> str:
    return _frame(TurnFailed(code=code, message=message))


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)


def _frame_payload(event: AgentEvent) -> tuple[str, dict[str, Any]]:
    if isinstance(event, SessionStarted):
        return 'session_started', {
            'session_id': event.session_id,
            'project_id': event.project_id,
            'status': event.status,
        }
    if isinstance(event, ThinkingDelta):
        return 'thinking_delta', {'delta': event.delta}
    if isinstance(event, MessageDelta):
        return 'message_delta', {'delta': event.delta}
    if isinstance(event, ToolCallNotice):
        return 'tool_call', {
            'tool_call_id': event.tool_call_id,
            'name': event.name,
            'arguments': event.arguments,
        }
    if isinstance(event, OperationCreated):
        return 'operation_created', asdict(event.operation)
    if isinstance(event, TurnDone):
        return 'done', {
            'session_id': event.session_id,
            'status': event.status,
            'pending_operation_ids': list(event.pending_operation_ids),
        }
    if isinstance(event, TurnFailed):
        return 'error', {
            'error': {'code': event.code, 'message': event.message}
        }
    raise TypeError(f'unsupported agent event: {type(event).__name__}')
