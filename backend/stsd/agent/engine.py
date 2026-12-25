'''上下文装配与流式拦截引擎。

``AgentLoopEngine`` 驱动最多 ``max_steps`` 步模型推理：流式转发思考与正文
增量，按工具注册表自动执行只读工具；一旦当前步捕获到至少一条需审批写工具，
在执行完同批只读工具后挂起循环，把控制权交还用户。

每轮进入前会话已由 ``AgentStore.acquire_turn``/``create_session`` 置为
``running``；本引擎只负责推理与工具调用，并在结束时用另一个短事务
``complete_turn``（正常）或 ``abort_turn``（异常）收尾。事务外绝不调用模型。
'''

from __future__ import annotations

import logging
import threading
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from typing import Any, cast

from stsd.agent import context as context_module
from stsd.agent import tools, views
from stsd.agent.context import PreparedContext
from stsd.agent.deps import AgentDeps
from stsd.agent.errors import AgentError, LLMProviderError, ToolFailure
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
from stsd.agent.ids import new_id, now_utc
from stsd.agent.ports import (
    LLMCompleted,
    LLMMessage,
    LLMRequest,
    LLMTextDelta,
    LLMThinkingDelta,
    LLMToolSpec,
)
from stsd.agent.state import (
    Message,
    Operation,
    OperationKind,
    SessionState,
    ToolCall,
    make_message,
    make_operation,
)
from stsd.agent.store import AgentStore
from stsd.agent.tools import ToolArgumentError, ToolContext, tool_result

logger = logging.getLogger(__name__)

MAX_STEPS_MESSAGE = (
    '已达到本轮最大推理步数，先停在这里。你可以继续提问，或审批/放弃'
    '待处理的操作。'
)


@dataclass(frozen=True)
class ModelTurn:
    '''一轮模型输出：正文与它发起的工具调用。'''

    text: str
    tool_calls: tuple[ToolCall, ...] = ()


class _TurnCancelled(Exception):
    '''内部信号：外部已主动取消当前轮次。'''


class AgentLoopEngine:
    '''一轮对话的模型循环：驱动模型、执行只读工具、拦截写工具。'''

    def __init__(self, deps: AgentDeps, store: AgentStore) -> None:
        self._deps = deps
        self._store = store

    def run(
        self,
        state: SessionState,
        prepared: PreparedContext,
        *,
        cancel: threading.Event | None = None,
    ) -> Iterator[AgentEvent]:
        '''执行一轮模型循环并产出流事件。'''

        deps = self._deps
        has_trials = deps.trials is not None
        llm_tools = tools.llm_tool_specs(has_trials=has_trials)
        tool_context = ToolContext(
            actor_id=state.actor_id,
            project_id=state.project_id,
            projects=deps.projects,
            library=deps.library,
            runs=deps.runs,
            writer=deps.writer,
            tasks=deps.tasks,
            settings=deps.settings,
            trials=deps.trials,
            environments=deps.environments,
            environment_writer=deps.environment_writer,
            scope_writer=deps.scope_writer,
        )

        turn_messages: list[Message] = []
        turn_operations: list[Operation] = []
        failure: AgentError | None = None
        finalize_failed = False
        final_state: SessionState | None = None

        try:
            yield SessionStarted(
                session_id=state.session_id,
                project_id=state.project_id,
                status='running',
            )

            messages = context_module.build_llm_messages(state, prepared)
            for _step in range(deps.settings.max_steps):
                if cancel is not None and cancel.is_set():
                    raise _TurnCancelled()
                completed = yield from _stream_model_step(
                    deps,
                    messages,
                    llm_tools,
                    project_id=state.project_id,
                    actor_id=state.actor_id,
                    cancel=cancel,
                )
                model_turn = ModelTurn(
                    text=completed.text,
                    tool_calls=tuple(
                        ToolCall(
                            call_id=call.call_id,
                            name=call.name,
                            arguments=call.arguments,
                        )
                        for call in completed.tool_calls
                    ),
                )
                assistant = make_message(
                    'assistant',
                    model_turn.text,
                    message_id=new_id('msg'),
                    created_at=now_utc(),
                    tool_calls=model_turn.tool_calls,
                )
                turn_messages.append(assistant)
                context_module.append_assistant(messages, assistant)

                read_calls, write_calls, unknown_calls = _partition(
                    model_turn.tool_calls, has_trials=has_trials
                )
                for call in read_calls:
                    arguments = _notice_arguments(call.arguments)
                    yield ToolCallNotice(
                        tool_call_id=call.call_id,
                        name=call.name,
                        arguments=arguments,
                    )
                _execute_reads(
                    tool_context,
                    read_calls,
                    turn_messages,
                    messages,
                    has_trials=has_trials,
                )
                for call in unknown_calls:
                    _close_tool_call(
                        turn_messages,
                        messages,
                        call.call_id,
                        tools.tool_error(
                            'UNKNOWN_TOOL', f'unknown tool {call.name!r}'
                        ),
                    )

                intercepted = False
                for call in write_calls:
                    operation, error_message = _intercept_write(
                        state.session_id,
                        call,
                        model=completed.model,
                        prompt_version=context_module.SYSTEM_PROMPT_VERSION,
                    )
                    if operation is not None:
                        turn_operations.append(operation)
                        intercepted = True
                        yield OperationCreated(
                            operation=views.operation_view(operation)
                        )
                    else:
                        _close_tool_call(
                            turn_messages,
                            messages,
                            call.call_id,
                            error_message or tools.tool_error(
                                'INVALID_ARGUMENT', 'invalid arguments'
                            ),
                        )
                if intercepted:
                    break
                if not model_turn.tool_calls:
                    break
            else:
                turn_messages.append(
                    make_message(
                        'assistant',
                        MAX_STEPS_MESSAGE,
                        message_id=new_id('msg'),
                        created_at=now_utc(),
                    )
                )
                yield MessageDelta(delta=MAX_STEPS_MESSAGE)
        except _TurnCancelled:
            failure = AgentError('agent turn was cancelled')
        except AgentError as exc:
            failure = exc
        except GeneratorExit:
            # 客户端断开/生成器被关闭：按中断收尾，把会话退回 idle。
            failure = AgentError('agent turn was interrupted')
            raise
        except Exception:
            logger.exception(
                'agent turn failed for session %s', state.session_id
            )
            failure = AgentError('internal error while running the model loop')
        finally:
            if cancel is not None and cancel.is_set():
                # 已由 cancel_session 显式重置状态；此处跳过落库以免覆盖后续轮次。
                final_state = None
            else:
                reserved = (
                    frozenset()
                    if failure is not None
                    else frozenset(
                        operation.tool_call_id
                        for operation in turn_operations
                    )
                )
                turn_messages = list(
                    _close_dangling(
                        turn_messages,
                        reserved_call_ids=reserved,
                    )
                )
                final_state = self._finalize(
                    state.session_id,
                    turn_messages,
                    turn_operations,
                    failed=failure is not None,
                )
                finalize_failed = final_state is None

        if failure is not None or finalize_failed:
            code = failure.code if failure is not None else 'AGENT_ERROR'
            message = (
                failure.message
                if failure is not None
                else 'failed to persist the agent turn'
            )
            yield TurnFailed(code=code, message=message)
            return
        yield TurnDone(
            session_id=state.session_id,
            status=final_state.status,
            pending_operation_ids=tuple(
                operation.operation_id
                for operation in final_state.pending_operations
            ),
        )

    # ------------------------------------------------------------------
    # 收尾
    # ------------------------------------------------------------------
    def _finalize(
        self,
        session_id: str,
        messages: list[Message],
        operations: list[Operation],
        *,
        failed: bool,
    ) -> SessionState | None:
        try:
            if failed:
                return self._store.abort_turn(
                    session_id, messages, now=now_utc()
                )
            return self._store.complete_turn(
                session_id, messages, operations, now=now_utc()
            )
        except Exception:  # pragma: no cover - 数据库故障
            logger.exception(
                'failed to persist agent turn for session %s', session_id
            )
            return None


# ---------------------------------------------------------------------------
# 工具调用处理
# ---------------------------------------------------------------------------
def _partition(
    calls: tuple[ToolCall, ...], *, has_trials: bool
) -> tuple[list[ToolCall], list[ToolCall], list[ToolCall]]:
    '''按注册表把工具调用分成只读、需审批写与未知三类。'''

    reads: list[ToolCall] = []
    writes: list[ToolCall] = []
    unknown: list[ToolCall] = []
    for call in calls:
        spec = tools.find_tool(call.name, has_trials=has_trials)
        if spec is None:
            unknown.append(call)
        elif spec.requires_approval:
            writes.append(call)
        else:
            reads.append(call)
    return reads, writes, unknown


def _execute_reads(
    tool_context: ToolContext,
    read_calls: list[ToolCall],
    turn_messages: list[Message],
    llm_messages: list[LLMMessage],
    *,
    has_trials: bool,
) -> None:
    for call in read_calls:
        content = _execute_read_call(
            tool_context, call, has_trials=has_trials
        )
        _close_tool_call(turn_messages, llm_messages, call.call_id, content)


def _execute_read_call(
    tool_context: ToolContext, call: ToolCall, *, has_trials: bool
) -> str:
    spec = tools.find_tool(call.name, has_trials=has_trials)
    if spec is None:  # pragma: no cover - _partition 已排除
        return tools.tool_error('UNKNOWN_TOOL', f'unknown tool {call.name!r}')
    try:
        arguments = tools.parse_arguments(call.arguments)
        payload = spec.execute(tool_context, arguments)
    except ToolFailure as exc:
        return tools.tool_error(exc.code, exc.message)
    except ToolArgumentError as exc:
        return tools.tool_error('INVALID_ARGUMENT', str(exc))
    except Exception as exc:
        logger.exception('read tool %s failed unexpectedly', call.name)
        return tools.tool_error(
            'INTERNAL_TOOL_ERROR', str(exc) or 'tool execution failed'
        )
    return tool_result(payload)


def _intercept_write(
    session_id: str,
    call: ToolCall,
    *,
    model: str | None = None,
    prompt_version: str | None = None,
) -> tuple[Operation | None, str | None]:
    try:
        arguments = tools.parse_arguments(call.arguments)
        payload = tools.prepare_write_arguments(call.name, arguments)
        if call.name == 'upsert_project_environment':
            payload = tools.sanitize_environment_write_payload(payload)
    except ToolArgumentError as exc:
        return None, tools.tool_error('INVALID_ARGUMENT', str(exc))
    operation = make_operation(
        session_id,
        cast(OperationKind, call.name),
        payload,
        call.call_id,
        operation_id=new_id('op'),
        created_at=now_utc(),
        model=model,
        prompt_version=prompt_version,
    )
    return operation, None


def _close_tool_call(
    turn_messages: list[Message],
    llm_messages: list[LLMMessage],
    call_id: str,
    content: str,
) -> None:
    message = make_message(
        'tool',
        content,
        message_id=new_id('msg'),
        created_at=now_utc(),
        tool_call_id=call_id,
    )
    turn_messages.append(message)
    context_module.append_tool_messages(llm_messages, [message])


def _close_dangling(
    turn_messages: list[Message], *, reserved_call_ids: frozenset[str]
) -> tuple[Message, ...]:
    '''异常中断时给未落库的调用补中断回执；正常挂起时保留待审批写调用。'''

    closed = {
        message.tool_call_id
        for message in turn_messages
        if message.role == 'tool' and message.tool_call_id is not None
    }
    extras: list[Message] = []
    for message in turn_messages:
        for call in message.tool_calls:
            if call.call_id in closed or call.call_id in reserved_call_ids:
                continue
            extras.append(
                make_message(
                    'tool',
                    tools.tool_error(
                        'TURN_ABORTED', 'tool execution was interrupted'
                    ),
                    message_id=new_id('msg'),
                    created_at=now_utc(),
                    tool_call_id=call.call_id,
                )
            )
            closed.add(call.call_id)
    return tuple(turn_messages) + tuple(extras)


# ---------------------------------------------------------------------------
# 模型流
# ---------------------------------------------------------------------------
def _stream_model_step(
    deps: AgentDeps,
    messages: list[LLMMessage],
    tools_spec: tuple[LLMToolSpec, ...],
    *,
    project_id: str,
    actor_id: str,
    cancel: threading.Event | None = None,
) -> Generator[AgentEvent, None, LLMCompleted]:
    '''消费一轮模型流，把增量转成流事件，返回本轮完成信息。'''

    completed: LLMCompleted | None = None
    text_parts: list[str] = []
    for event in deps.llm.stream(
        LLMRequest(
            messages=tuple(messages),
            tools=tools_spec,
            project_id=project_id,
            actor_id=actor_id,
        )
    ):
        if cancel is not None and cancel.is_set():
            raise _TurnCancelled()
        if isinstance(event, LLMThinkingDelta):
            yield ThinkingDelta(delta=event.delta)
        elif isinstance(event, LLMTextDelta):
            text_parts.append(event.delta)
            yield MessageDelta(delta=event.delta)
        elif isinstance(event, LLMCompleted):
            completed = event
    if completed is None:
        raise LLMProviderError(
            'model stream ended without a completion event'
        )
    if completed.text:
        return completed
    return LLMCompleted(
        text=''.join(text_parts),
        tool_calls=completed.tool_calls,
        model=completed.model,
    )


def _notice_arguments(raw: str) -> dict[str, Any]:
    try:
        return dict(tools.parse_arguments(raw))
    except ToolArgumentError:
        return {}
