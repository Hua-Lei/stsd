'''应用服务：会话用例与审批服务。

每个用例只做四类事：校验命令、用 ``AgentStore`` 的短事务推进状态、在事务外
做长耗时工作（上下文取数、模型循环、审批写库）、把读模型交回调用方。
决议服务从工具注册表按 ``operation.kind`` 取出 ``ToolSpec`` 并执行它，
因此新增写工具不需要修改本文件的分派逻辑。批量决议会先全量校验、再按
请求顺序串行执行；处理完本次提交后若已无挂起操作，立即用更新后的历史
自动续跑一次模型循环，用户不需要再发一条消息推动对话。

本轮对话被中断（客户端断开、进程崩溃）留下的 ``running`` 会话会在下一次
写请求进入时按超时阈值回收；进程启动时还有一次全量回收
（``bootstrap`` 调 ``store.recover_interrupted``）。

写用例库与最终落库之间没有跨模块原子性：进程若在写库成功后、结果落库前
崩溃，操作会因占位过期重新可审批，非幂等写入可能重复一次，需要调用方或
后续的幂等/对账机制兜底。
'''

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta

from stsd.agent import tools, views
from stsd.agent.command import (
    CancelSession,
    Chat,
    GetSession,
    GetSessionProject,
    ListSessions,
    OperationDecision,
    ResolveOperations,
    StartSession,
)
from stsd.agent.context import ContextAssembler, PreparedContext
from stsd.agent.deps import AgentDeps
from stsd.agent.engine import AgentLoopEngine
from stsd.agent.errors import (
    AgentError,
    InvalidArgument,
    LLMProviderError,
    OperationNotPending,
    SessionBusy,
    SessionNotFound,
    ToolFailure,
)
from stsd.agent.events import (
    AgentEvent,
    SessionStarted,
    TurnDone,
    TurnFailed,
)
from stsd.agent.ids import new_id, now_utc
from stsd.agent.state import (
    Approved,
    ContextReference,
    Operation,
    Rejected,
    SessionState,
    references_from,
    require_actor,
    require_text,
)
from stsd.agent.store import AgentStore
from stsd.agent.tools import ToolArgumentError, ToolContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionTurn:
    '''一次生成类写操作的同步返回部分。

    ``events`` 是单次消费的迭代器：HTTP 层把它封装成 SSE，同步门面把它收干
    后返回 ``SessionView``。前置校验失败在这个对象返回之前抛出。
    '''

    session_id: str
    project_id: str
    events: Iterator[AgentEvent]


class AgentService:
    '''会话用例与审批服务的应用层。'''

    def __init__(self, deps: AgentDeps, store: AgentStore) -> None:
        self._deps = deps
        self._store = store
        self._assembler = ContextAssembler(deps)
        self._engine = AgentLoopEngine(deps, store)
        self._lock = threading.Lock()
        self._cancels: dict[str, threading.Event] = {}

    # ------------------------------------------------------------------
    # 生成类写操作
    # ------------------------------------------------------------------
    def start_session_stream(self, command: StartSession) -> SessionTurn:
        '''校验命令并装配上下文；会话在事件流真正开始时才落库。

        状态迁移放进生成器：客户端在 SSE 流开始消费前断开时，不会留下
        一条永远处于 ``running`` 的会话。
        '''
        actor_id = require_actor(command.actor_id)
        project_id = require_text(command.project_id, 'project_id')
        prompt = require_text(command.prompt, 'prompt')
        references = references_from(command.references)
        self._recover_stale()
        prepared = self._assembler.assemble(project_id, references)
        session_id = new_id('ses')

        return SessionTurn(
            session_id=session_id,
            project_id=project_id,
            events=self._start_events(
                session_id,
                actor_id,
                project_id,
                prompt,
                references,
                prepared,
            ),
        )

    def chat_stream(self, command: Chat) -> SessionTurn:
        '''校验会话后返回事件流；用户消息与 running 状态在流开始时才落库。'''
        actor_id = require_actor(command.actor_id)
        session_id = require_text(command.session_id, 'session_id')
        prompt = require_text(command.prompt, 'prompt')
        references = references_from(command.references)
        self._recover_stale()

        state = self._require_state(session_id)
        state.ensure_owned(actor_id)
        state.ensure_not_running()
        project_id = state.project_id
        prepared = self._assembler.assemble(project_id, references)

        return SessionTurn(
            session_id=session_id,
            project_id=project_id,
            events=self._chat_events(
                session_id, prompt, references, prepared
            ),
        )

    def start_session(self, command: StartSession) -> views.SessionView:
        return self._drain_turn(self.start_session_stream(command))

    def chat(self, command: Chat) -> views.SessionView:
        return self._drain_turn(self.chat_stream(command))

    # ------------------------------------------------------------------
    # 审批
    # ------------------------------------------------------------------
    def resolve_operations_stream(
        self, command: ResolveOperations
    ) -> SessionTurn:
        '''批量决议：先全量校验、再串行执行，最后只续跑一次。'''

        return self._turn_after_decision(self._resolve_operations(command))

    def resolve_operations(
        self, command: ResolveOperations
    ) -> views.SessionView:
        return self._drain_turn(self.resolve_operations_stream(command))

    def _resolve_operations(self, command: ResolveOperations) -> SessionState:
        actor_id = require_actor(command.actor_id)
        session_id = require_text(command.session_id, 'session_id')
        decisions = _normalize_decisions(command.decisions)
        self._recover_stale()

        state = self._require_state(session_id)
        state.ensure_owned(actor_id)
        state.ensure_not_running()
        if self._store.has_claimed(session_id):
            raise SessionBusy(session_id)

        # 全量前置校验：任意一条不合法都整批拒绝，此时尚未写库。
        for decision in decisions:
            operation = state.operation(decision.operation_id)
            if not operation.is_pending:
                raise OperationNotPending(decision.operation_id)

        for decision in decisions:
            operation = state.operation(decision.operation_id)
            if not self._store.claim_operation(
                operation.operation_id, now=now_utc()
            ):
                raise OperationNotPending(operation.operation_id)
            if decision.action == 'approve':
                try:
                    outcome = self._execute_write(operation, state)
                except Exception:
                    self._store.release_claim(operation.operation_id)
                    raise
            else:
                outcome = Rejected()
            state = self._store.resolve_operation(
                operation.operation_id,
                outcome,
                now=now_utc(),
                new_id=new_id,
            )
        return state

    def cancel_session(self, command: CancelSession) -> views.SessionView:
        '''主动取消运行中的轮次并解除会话锁定。'''

        actor_id = require_actor(command.actor_id)
        session_id = require_text(command.session_id, 'session_id')
        state = self._require_state(session_id)
        state.ensure_owned(actor_id)
        with self._lock:
            event = self._cancels.get(session_id)
        if event is not None:
            event.set()
        updated = self._store.cancel_session(session_id, now=now_utc())
        return views.session_view(updated)

    # ------------------------------------------------------------------
    # 读接口
    # ------------------------------------------------------------------
    def get_session(self, command: GetSession) -> views.SessionView:
        actor_id = require_actor(command.actor_id)
        session_id = require_text(command.session_id, 'session_id')
        # 读接口也顺手回收超时运行会话，客户端不必等到下一次写请求。
        self._recover_stale()
        state = self._require_state(session_id)
        state.ensure_owned(actor_id)
        return views.session_view(state)

    def session_project_id(self, command: GetSessionProject) -> str | None:
        session_id = require_text(command.session_id, 'session_id')
        state = self._store.get_session(session_id)
        return None if state is None else state.project_id

    def list_sessions(
        self, command: ListSessions
    ) -> list[views.SessionSummary]:
        actor_id = require_actor(command.actor_id)
        project_id = require_text(command.project_id, 'project_id')
        self._recover_stale()
        return [
            views.session_summary(state)
            for state in self._store.list_sessions(project_id, actor_id)
        ]

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _turn_after_decision(self, state: SessionState) -> SessionTurn:
        '''把决议后的会话转成 SSE 事件流。

        无挂起操作时自动续跑本轮模型循环：不追加用户消息，直接把会话置回
        running 并用完整历史（含刚写入的工具回执）再驱动引擎。
        ``running`` 的写入推迟到事件流开始消费；客户端在续跑流开始前断开时，
        会话保持 ``idle``，不会变成无人收尾的僵尸会话。
        仍有挂起操作或续跑无法启动时，返回一个只含 ``STARTED | DONE`` 的
        占位短事件流，让前端仍能用同一协议刷新状态。
        '''

        if state.status != 'idle':
            current = self._store.get_session(state.session_id) or state
            return SessionTurn(
                current.session_id,
                current.project_id,
                self._static_events(current),
            )
        try:
            prepared = self._assembler.assemble(state.project_id, ())
        except Exception:  # pragma: no cover - 项目/端口/数据库异常
            logger.exception(
                'failed to start agent continuation for session %s',
                state.session_id,
            )
            current = self._store.get_session(state.session_id) or state
            return SessionTurn(
                current.session_id,
                current.project_id,
                self._static_events(current),
            )
        return SessionTurn(
            state.session_id,
            state.project_id,
            self._resume_events(state, prepared),
        )

    def _run_engine(
        self, state: SessionState, prepared: PreparedContext
    ) -> Iterator[AgentEvent]:
        cancel = threading.Event()
        with self._lock:
            self._cancels[state.session_id] = cancel
        try:
            yield from self._engine.run(state, prepared, cancel=cancel)
        finally:
            with self._lock:
                if self._cancels.get(state.session_id) is cancel:
                    self._cancels.pop(state.session_id, None)

    def _start_events(
        self,
        session_id: str,
        actor_id: str,
        project_id: str,
        prompt: str,
        references: tuple[ContextReference, ...],
        prepared: PreparedContext,
    ) -> Iterator[AgentEvent]:
        '''事件流开始时创建会话并驱动第一轮模型循环。'''
        state = SessionState.start(
            session_id=session_id,
            actor_id=actor_id,
            project_id=project_id,
            prompt=prompt,
            references=references,
            user_message_id=new_id('msg'),
            now=now_utc(),
        )
        self._store.create_session(state)
        yield from self._run_engine(state, prepared)

    def _chat_events(
        self,
        session_id: str,
        prompt: str,
        references: tuple[ContextReference, ...],
        prepared: PreparedContext,
    ) -> Iterator[AgentEvent]:
        '''事件流开始时进入新一轮并驱动模型循环。'''
        current = self._store.acquire_turn(
            session_id,
            prompt,
            references,
            user_message_id=new_id('msg'),
            now=now_utc(),
            new_id=new_id,
        )
        yield from self._run_engine(current, prepared)

    def _resume_events(
        self, state: SessionState, prepared: PreparedContext
    ) -> Iterator[AgentEvent]:
        '''事件流开始时把会话置回 running，再驱动审批后的续跑。'''
        try:
            resumed = self._store.resume_turn(
                state.session_id, now=now_utc()
            )
        except SessionBusy:
            current = self._store.get_session(state.session_id) or state
            yield from self._static_events(current)
            return
        except Exception:  # pragma: no cover - 数据库异常
            logger.exception(
                'failed to resume agent continuation for session %s',
                state.session_id,
            )
            current = self._store.get_session(state.session_id) or state
            yield from self._static_events(current)
            return
        yield from self._run_engine(resumed, prepared)

    @staticmethod
    def _static_events(state: SessionState) -> Iterator[AgentEvent]:
        yield SessionStarted(
            session_id=state.session_id,
            project_id=state.project_id,
            status=state.status,
        )
        yield TurnDone(
            session_id=state.session_id,
            status=state.status,
            pending_operation_ids=tuple(
                operation.operation_id
                for operation in state.pending_operations
            ),
        )

    def _require_state(self, session_id: str) -> SessionState:
        state = self._store.get_session(session_id)
        if state is None:
            raise SessionNotFound(session_id)
        return state

    def _execute_write(
        self, operation: Operation, state: SessionState
    ) -> Approved | Rejected:
        '''从工具注册表取写工具并执行；业务错误变成被丢弃的操作。'''

        spec = tools.find_tool(operation.kind)
        if spec is None or not spec.requires_approval:  # pragma: no cover
            raise AgentError(
                f'operation kind {operation.kind!r} has no tool'
            )
        operation_provenance = {
            'source': 'ai',
            'model': operation.model,
            'prompt_version': operation.prompt_version,
            'agent_session_id': operation.session_id,
            'agent_operation_id': operation.operation_id,
            'generated_at': (
                operation.created_at.isoformat()
                if operation.created_at is not None
                else None
            ),
        }
        context = self._tool_context(
            state, operation_provenance=operation_provenance
        )
        try:
            result = spec.execute(context, dict(operation.payload))
        except ToolFailure as exc:
            return Rejected(error_code=exc.code, error_message=exc.message)
        except ToolArgumentError as exc:
            return Rejected(
                error_code='INVALID_ARGUMENT', error_message=str(exc)
            )
        except Exception as exc:
            logger.exception(
                'write tool %s failed unexpectedly', operation.kind
            )
            return Rejected(
                error_code='INTERNAL_TOOL_ERROR',
                error_message=str(exc) or 'tool execution failed',
            )
        return Approved(result=result)

    def _tool_context(
        self,
        state: SessionState,
        *,
        operation_provenance: dict[str, object] | None = None,
    ) -> ToolContext:
        deps = self._deps
        return ToolContext(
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
            operation_provenance=operation_provenance,
        )

    def _drain_turn(self, turn: SessionTurn) -> views.SessionView:
        failure: TurnFailed | None = None
        for event in turn.events:
            if isinstance(event, TurnFailed):
                failure = event
        if failure is not None:
            raise_turn_failure(failure)
        return views.session_view(self._require_state(turn.session_id))

    def _recover_stale(self) -> None:
        '''回收超时未收尾的 running 会话与遗留审批占位。'''

        threshold = now_utc() - timedelta(
            seconds=self._deps.settings.stale_turn_seconds
        )
        try:
            self._store.recover_interrupted(
                running_before=threshold, claims_before=threshold
            )
        except Exception:  # pragma: no cover - 环境问题只记日志
            logger.exception('failed to recover stale agent turns')


def _normalize_decisions(
    decisions: Sequence[OperationDecision],
) -> tuple[OperationDecision, ...]:
    '''校验决议列表：非空、逐项合法、operation_id 不重复。'''
    if isinstance(decisions, (str, bytes)) or not isinstance(
        decisions, Sequence
    ):
        raise InvalidArgument(
            'decisions must be a sequence of OperationDecision'
        )
    if not decisions:
        raise InvalidArgument('decisions must not be empty')

    normalized: list[OperationDecision] = []
    seen: set[str] = set()
    for decision in decisions:
        if not isinstance(decision, OperationDecision):
            raise InvalidArgument(
                'each decision must be an OperationDecision'
            )
        operation_id = require_text(decision.operation_id, 'operation_id')
        if decision.action not in ('approve', 'discard'):
            raise InvalidArgument(
                "decision action must be 'approve' or 'discard'"
            )
        if operation_id in seen:
            raise InvalidArgument(
                f'duplicate operation_id {operation_id!r}'
            )
        seen.add(operation_id)
        normalized.append(
            OperationDecision(
                operation_id=operation_id, action=decision.action
            )
        )
    return tuple(normalized)


def raise_turn_failure(failure: TurnFailed) -> None:
    if failure.code == LLMProviderError.code:
        raise LLMProviderError(failure.message)
    raise AgentError(failure.message)
