'''Agent 的 HTTP 路由。

生成类写操作以 SSE 流返回：流开启前的业务错误交给全局错误处理器，流开启后
把服务层事件翻译成 ``docs/modules/agent/stream.md`` 规定的帧；迭代中途的
异常收敛成一条 ``error`` 帧再结束，避免半截流挂起。
'''

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterable, Iterator
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from stsd.agent.command import (
    CancelSession,
    Chat,
    GetSession,
    ListSessions,
    OperationDecision,
    ResolveOperations,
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
from stsd.api.deps import (
    ContextDep,
    ProjectMemberDep,
    SessionMemberDep,
)
from stsd.api.schemas import (
    ERROR_RESPONSES,
    ChatRequest,
    ContextReferenceRequest,
    ResolveOperationsRequest,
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
SSE_KEEPALIVE_SECONDS = 15.0
SSE_KEEPALIVE_FRAME = ': keepalive\n\n'


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@router.post('/projects/{project_id}/agent/sessions')
def start_session(
    project_id: str,
    payload: StartSessionRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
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
    actor: SessionMemberDep,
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
    session_id: str, context: ContextDep, actor: SessionMemberDep
) -> SessionView:
    return context.agent.get_session(
        GetSession(actor_id=actor, session_id=session_id)
    )


@router.get('/projects/{project_id}/agent/sessions')
def list_sessions(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
) -> list[SessionSummary]:
    return context.agent.list_sessions(
        ListSessions(actor_id=actor, project_id=project_id)
    )


@router.post('/agent/sessions/{session_id}/cancel')
def cancel_session(
    session_id: str, context: ContextDep, actor: SessionMemberDep
) -> SessionView:
    return context.agent.cancel_session(
        CancelSession(actor_id=actor, session_id=session_id)
    )


@router.post('/agent/sessions/{session_id}/decisions')
def resolve_operations(
    session_id: str,
    payload: ResolveOperationsRequest,
    context: ContextDep,
    actor: SessionMemberDep,
) -> StreamingResponse:
    '''会话级批量决议；处理完后端只会续跑一次模型循环。'''

    turn = context.agent.resolve_operations_stream(
        ResolveOperations(
            actor_id=actor,
            session_id=session_id,
            decisions=[
                OperationDecision(
                    operation_id=decision.operation_id,
                    action=decision.action,
                )
                for decision in payload.decisions
            ],
        )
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
        _stream_async(events), media_type=SSE_MEDIA_TYPE, headers=SSE_HEADERS
    )


async def _stream_async(
    events: Iterable[AgentEvent],
    *,
    keepalive_seconds: float = SSE_KEEPALIVE_SECONDS,
) -> AsyncIterator[str]:
    '''把同步事件流包成异步流，并在客户端断开时关闭底层生成器。

    Starlette 对同步迭代器不会在连接断开时调用 ``close()``；Agent 的
    ``running`` 状态由生成器的 ``finally`` 收尾，如果生成器一直被搁置，
    就会留下永远处理中的会话。这里在取消/异常时主动关闭，必要时等线程
    里的 ``next()`` 结束后再关闭，避免 ``generator already executing``。
    等待事件期间定期发送 SSE 注释帧，避免长思考/试跑时连接被代理掐断。
    '''

    iterator = _stream(events)
    loop = asyncio.get_running_loop()
    future: asyncio.Future[tuple[bool, str | None]] | None = None

    def next_frame() -> tuple[bool, str | None]:
        try:
            return True, next(iterator)
        except StopIteration:
            return False, None

    def close_iterator() -> None:
        try:
            iterator.close()
        except (RuntimeError, ValueError):
            # 生成器仍在其它线程执行；由 done 回调在它结束后再关闭。
            pass

    def close_when_done(done_future: asyncio.Future[tuple[bool, str | None]]) -> None:
        try:
            done_future.result()
        except BaseException:
            pass
        close_iterator()

    try:
        while True:
            future = loop.run_in_executor(None, next_frame)
            while True:
                try:
                    more, frame = await asyncio.wait_for(
                        asyncio.shield(future), timeout=keepalive_seconds
                    )
                    break
                except TimeoutError:
                    yield SSE_KEEPALIVE_FRAME
            if not more or frame is None:
                return
            yield frame
    finally:
        if future is not None and not future.done():
            future.add_done_callback(close_when_done)
        else:
            close_iterator()


def _stream(events: Iterable[AgentEvent]) -> Iterator[str]:
    iterator = iter(events)
    try:
        for event in iterator:
            yield _frame(event)
    except AgentError as exc:
        logger.warning('agent stream failed with %s', exc.code)
        yield _error_frame(exc.code, exc.message)
    except Exception:
        logger.exception('agent stream crashed')
        yield _error_frame('INTERNAL_ERROR', 'internal server error')
    finally:
        # ``for`` 不会在生成器被关闭时关闭底层迭代器；不显式关闭的话，
        # Agent 引擎的 ``finally`` 收尾可能永远不执行，会话会卡在 running。
        close = getattr(iterator, 'close', None)
        if close is not None:
            try:
                close()
            except (RuntimeError, ValueError):
                pass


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
