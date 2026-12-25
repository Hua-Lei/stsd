'''纯内存会话状态机。

``SessionState`` 表达单个会话在内存中的不变量（``idle`` / ``running`` /
``awaiting_op``）。它不持有数据库连接，也不读时钟或生成 UUID：进入、结束一轮
对话以及决议一条操作时，先校验状态转移条件，再产出不可变的变更指令
（``TurnBeginTransition`` / ``TurnEndTransition`` / ``OperationResolution``），
由存储层在一个短事务里应用并追加持久化。

状态规则见 ``docs/modules/agent/session.md``：``running`` 拒绝并发、进入新
一轮时作废遗留 pending 操作并补齐 tool 回执、每条被决议的操作向历史追加回执，
没有挂起操作时回到 ``idle``。
'''

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from stsd.agent.errors import (
    InvalidArgument,
    OperationNotFound,
    OperationNotPending,
    SessionBusy,
    SessionNotFound,
)

SessionStatus = Literal['idle', 'running', 'awaiting_op']
MessageRole = Literal['user', 'assistant', 'tool']
OperationStatus = Literal['pending', 'approved', 'discarded']
OperationKind = Literal[
    'create_section',
    'add_testpoint',
    'revise_testpoint',
    'set_implementation',
    'create_task',
    'add_task_items',
    'upsert_project_environment',
    'update_version_scope',
]
ContextKind = Literal[
    'project_version',
    'section',
    'testpoint',
    'testpoint_revision',
    'task_run',
]

CONTEXT_KINDS: tuple[ContextKind, ...] = (
    'project_version',
    'section',
    'testpoint',
    'testpoint_revision',
    'task_run',
)
TITLE_LIMIT = 60
REJECTED_TOOL_MESSAGE = 'rejected by user'

IdFactory = Callable[[str], str]
'''由服务层注入的标识生成器：``new_id('msg')`` 返回 ``msg_...``。'''


# ---------------------------------------------------------------------------
# 值对象与输入校验
# ---------------------------------------------------------------------------
def title_from_prompt(prompt: str) -> str:
    '''列表里的会话标题取首条用户输入，折叠空白并截断。'''

    text = ' '.join(prompt.split())
    if len(text) > TITLE_LIMIT:
        return text[: TITLE_LIMIT - 1] + '…'
    return text


def require_actor(actor_id: str) -> str:
    '''命令里的操作者标识必须是非空字符串。'''

    if not isinstance(actor_id, str) or not actor_id.strip():
        raise InvalidArgument('actor_id must not be empty')
    return actor_id.strip()


def require_text(value: str, field: str) -> str:
    '''命令里的必填文本字段校验。'''

    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f'{field} must not be empty')
    return value.strip()


@dataclass(frozen=True)
class ContextReference:
    '''用户带指代的一条结构化引用；前端只传标识，不拼接业务文本。'''

    kind: ContextKind
    target_id: str
    revision_ver: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in CONTEXT_KINDS:
            raise InvalidArgument(
                f'reference kind must be one of {CONTEXT_KINDS}, '
                f'got {self.kind!r}'
            )
        if not isinstance(self.target_id, str) or not self.target_id.strip():
            raise InvalidArgument('reference target_id must not be empty')
        if self.kind == 'testpoint_revision':
            if self.revision_ver is None:
                raise InvalidArgument(
                    'testpoint_revision reference requires revision_ver'
                )
        elif self.revision_ver is not None:
            raise InvalidArgument(
                'revision_ver is only allowed for testpoint_revision'
            )
        if self.revision_ver is not None and (
            isinstance(self.revision_ver, bool)
            or not isinstance(self.revision_ver, int)
            or self.revision_ver < 1
        ):
            raise InvalidArgument('revision_ver must be a positive integer')
        object.__setattr__(self, 'target_id', self.target_id.strip())

    def to_dict(self) -> dict[str, Any]:
        return {
            'kind': self.kind,
            'target_id': self.target_id,
            'revision_ver': self.revision_ver,
        }

    @classmethod
    def from_dict(cls, data: object) -> ContextReference:
        if not isinstance(data, Mapping):
            raise InvalidArgument('reference must be an object')
        try:
            return cls(
                kind=data['kind'],
                target_id=data['target_id'],
                revision_ver=data.get('revision_ver'),
            )
        except KeyError as exc:
            raise InvalidArgument(
                f'reference is missing {exc.args[0]!r}'
            ) from exc


def references_from(
    references: Iterable[object],
) -> tuple[ContextReference, ...]:
    '''校验命令里的引用列表；非 ``ContextReference`` 一律视为入参错误。'''

    result: list[ContextReference] = []
    for reference in references:
        if not isinstance(reference, ContextReference):
            raise InvalidArgument(
                'references must contain ContextReference values'
            )
        result.append(reference)
    return tuple(result)


@dataclass(frozen=True)
class ToolCall:
    '''模型发起的一次工具调用；arguments 保留模型给出的原始 JSON 文本。'''

    call_id: str
    name: str
    arguments: str

    def to_dict(self) -> dict[str, str]:
        return {
            'call_id': self.call_id,
            'name': self.name,
            'arguments': self.arguments,
        }

    @classmethod
    def from_dict(cls, data: object) -> ToolCall:
        if not isinstance(data, Mapping):
            raise TypeError('tool call must be an object')
        try:
            return cls(
                call_id=data['call_id'],
                name=data['name'],
                arguments=data['arguments'],
            )
        except KeyError as exc:
            raise TypeError(
                f'tool call is missing {exc.args[0]!r}'
            ) from exc


@dataclass(frozen=True)
class Message:
    '''会话历史中的一条消息。

    ``seq`` 在消息被追加进会话时由状态迁移分配。``user`` 消息只保存原始输入
    与引用标识；``assistant`` 消息可携带工具调用；``tool`` 消息以
    ``tool_call_id`` 闭合对应的调用。
    '''

    message_id: str
    seq: int
    role: MessageRole
    content: str
    created_at: datetime
    tool_call_id: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    references: tuple[ContextReference, ...] = ()


@dataclass(frozen=True)
class Operation:
    '''被拦截的写工具调用。

    状态只能从 ``pending`` 单向变成 ``approved`` 或 ``discarded``；
    ``tool_call_id`` 把操作绑定到模型历史里的那次调用，决议时据此补上回执。
    '''

    operation_id: str
    session_id: str
    kind: OperationKind
    status: OperationStatus
    payload: Mapping[str, Any]
    tool_call_id: str
    created_at: datetime
    result: Mapping[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    decided_at: datetime | None = None
    model: str | None = None
    prompt_version: str | None = None

    @property
    def is_pending(self) -> bool:
        return self.status == 'pending'


def make_message(
    role: MessageRole,
    content: str,
    *,
    message_id: str,
    created_at: datetime,
    tool_call_id: str | None = None,
    tool_calls: Sequence[ToolCall] = (),
    references: Sequence[ContextReference] = (),
) -> Message:
    return Message(
        message_id=message_id,
        seq=0,
        role=role,
        content=content,
        created_at=created_at,
        tool_call_id=tool_call_id,
        tool_calls=tuple(tool_calls),
        references=tuple(references),
    )


def make_operation(
    session_id: str,
    kind: OperationKind,
    payload: Mapping[str, Any],
    tool_call_id: str,
    *,
    operation_id: str,
    created_at: datetime,
    model: str | None = None,
    prompt_version: str | None = None,
) -> Operation:
    return Operation(
        operation_id=operation_id,
        session_id=session_id,
        kind=kind,
        status='pending',
        payload=dict(payload),
        tool_call_id=tool_call_id,
        created_at=created_at,
        model=model,
        prompt_version=prompt_version,
    )


@dataclass(frozen=True)
class Approved:
    '''审批执行成功，``result`` 是写进工具回执的实体标识。'''

    result: Mapping[str, Any]


@dataclass(frozen=True)
class Rejected:
    '''审批执行失败或用户主动丢弃；``error_code`` 为空表示用户丢弃。'''

    error_code: str | None = None
    error_message: str | None = None


OperationOutcome = Approved | Rejected


# ---------------------------------------------------------------------------
# 变更指令
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TurnBeginTransition:
    '''进入新一轮对话的不可变变更指令。

    包含要追加的取消回执与用户消息、需要作废的 pending 操作；状态置为
    ``running``。
    '''

    messages: tuple[Message, ...]
    discarded_operations: tuple[Operation, ...]
    now: datetime

    def apply(self, state: SessionState) -> SessionState:
        operations = _replace_operations(
            state.operations, self.discarded_operations
        )
        messages = _append_messages(state.messages, self.messages)
        return replace(
            state,
            status='running',
            messages=messages,
            operations=operations,
            updated_at=self.now,
        )


@dataclass(frozen=True)
class TurnEndTransition:
    '''结束一轮对话的不可变变更指令。

    包含本轮新增的 assistant/tool 消息与拦截出的操作；最终状态由传入的
    ``status`` 决定（``idle`` 或 ``awaiting_op``）。
    '''

    messages: tuple[Message, ...]
    operations: tuple[Operation, ...]
    status: SessionStatus
    now: datetime

    def apply(self, state: SessionState) -> SessionState:
        messages = _append_messages(state.messages, self.messages)
        operations = state.operations + self.operations
        return replace(
            state,
            status=self.status,
            messages=messages,
            operations=operations,
            updated_at=self.now,
        )


@dataclass(frozen=True)
class TurnResumeTransition:
    '''审批全部处理完后自动续跑本轮模型循环的不可变变更指令。

    不追加用户消息，只把会话从 ``idle`` 置回 ``running``；历史里已经包含
    刚写入的工具回执，模型可以据此继续推理。
    '''

    now: datetime

    def apply(self, state: SessionState) -> SessionState:
        return replace(state, status='running', updated_at=self.now)


@dataclass(frozen=True)
class OperationResolution:
    '''一条操作被批准/丢弃后的不可变变更指令。'''

    operation: Operation
    message: Message
    status: SessionStatus
    now: datetime

    def apply(self, state: SessionState) -> SessionState:
        operations = _replace_operations(
            state.operations, (self.operation,)
        )
        messages = _append_messages(state.messages, (self.message,))
        return replace(
            state,
            status=self.status,
            messages=messages,
            operations=operations,
            updated_at=self.now,
        )


# ---------------------------------------------------------------------------
# 会话快照
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SessionState:
    '''单个会话的内存状态快照；所有迁移通过返回变更指令完成。'''

    session_id: str
    project_id: str
    actor_id: str
    title: str
    status: SessionStatus
    created_at: datetime
    updated_at: datetime
    messages: tuple[Message, ...] = ()
    operations: tuple[Operation, ...] = ()

    # ---- 查询与归属 -------------------------------------------------
    @property
    def pending_operations(self) -> tuple[Operation, ...]:
        return tuple(
            operation
            for operation in self.operations
            if operation.is_pending
        )

    def ensure_owned(self, actor_id: str) -> None:
        if self.actor_id != actor_id:
            raise SessionNotFound(self.session_id)

    def ensure_not_running(self) -> None:
        if self.status == 'running':
            raise SessionBusy(self.session_id)

    def operation(self, operation_id: str) -> Operation:
        for operation in self.operations:
            if operation.operation_id == operation_id:
                return operation
        raise OperationNotFound(operation_id)

    def approval_plan(self, operation_id: str) -> Operation:
        '''审批前校验：会话不忙、操作存在且仍为 pending。'''

        self.ensure_not_running()
        operation = self.operation(operation_id)
        if not operation.is_pending:
            raise OperationNotPending(operation_id)
        return operation

    # ---- 创建与状态迁移 ---------------------------------------------
    @classmethod
    def start(
        cls,
        *,
        session_id: str,
        actor_id: str,
        project_id: str,
        prompt: str,
        references: Sequence[ContextReference],
        user_message_id: str,
        now: datetime,
    ) -> SessionState:
        '''创建会话：状态为 running，第一条消息是用户输入。'''

        message = make_message(
            'user',
            prompt,
            message_id=user_message_id,
            created_at=now,
            references=references,
        )
        return cls(
            session_id=session_id,
            project_id=project_id,
            actor_id=actor_id,
            title=title_from_prompt(prompt),
            status='running',
            created_at=now,
            updated_at=now,
            messages=(replace(message, seq=1),),
        )

    def begin_turn(
        self,
        prompt: str,
        references: Sequence[ContextReference],
        *,
        user_message_id: str,
        now: datetime,
        new_id: IdFactory,
    ) -> TurnBeginTransition:
        '''进入新一轮：作废遗留 pending 操作并补齐取消回执。'''

        self.ensure_not_running()
        pending = self.pending_operations
        discarded = tuple(
            replace(operation, status='discarded', decided_at=now)
            for operation in pending
        )
        receipts = tuple(
            make_message(
                'tool',
                REJECTED_TOOL_MESSAGE,
                message_id=new_id('msg'),
                created_at=now,
                tool_call_id=operation.tool_call_id,
            )
            for operation in pending
        )
        user_message = make_message(
            'user',
            prompt,
            message_id=user_message_id,
            created_at=now,
            references=references,
        )
        return TurnBeginTransition(
            messages=receipts + (user_message,),
            discarded_operations=discarded,
            now=now,
        )

    def end_turn(
        self,
        messages: Sequence[Message],
        operations: Sequence[Operation] = (),
        *,
        failed: bool = False,
        now: datetime,
    ) -> TurnEndTransition:
        '''结束一轮：决定落 idle 还是 awaiting_op。'''

        pending_count = len(operations) + len(self.pending_operations)
        status: SessionStatus
        if failed:
            status = 'idle'
        elif pending_count:
            status = 'awaiting_op'
        else:
            status = 'idle'
        return TurnEndTransition(
            messages=tuple(messages),
            operations=tuple(operations),
            status=status,
            now=now,
        )

    def resume_turn(self, *, now: datetime) -> TurnResumeTransition:
        '''审批完成后继续本轮模型循环；仅允许从 ``idle`` 进入。'''

        if self.status != 'idle':
            raise SessionBusy(self.session_id)
        if self.pending_operations:
            raise SessionBusy(self.session_id)
        return TurnResumeTransition(now=now)

    def resolve_operation(
        self,
        operation_id: str,
        outcome: OperationOutcome,
        *,
        now: datetime,
        new_id: IdFactory,
    ) -> OperationResolution:
        '''校验后把一条 pending 操作决议为 approved/discarded 并生成回执。'''

        operation = self.operation(operation_id)
        if not operation.is_pending:
            raise OperationNotPending(operation_id)

        if isinstance(outcome, Approved):
            settled = replace(
                operation,
                status='approved',
                result=dict(outcome.result),
                decided_at=now,
            )
            content = _tool_content(
                {'approved': True, 'result': outcome.result}
            )
        else:
            settled = replace(
                operation,
                status='discarded',
                error_code=outcome.error_code,
                error_message=outcome.error_message,
                decided_at=now,
            )
            if outcome.error_code is None:
                content = REJECTED_TOOL_MESSAGE
            else:
                content = _tool_content(
                    {
                        'error': {
                            'code': outcome.error_code,
                            'message': outcome.error_message,
                        }
                    }
                )

        message = make_message(
            'tool',
            content,
            message_id=new_id('msg'),
            created_at=now,
            tool_call_id=operation.tool_call_id,
        )
        remaining = [
            item
            for item in self.operations
            if item.operation_id != operation_id and item.is_pending
        ]
        status: SessionStatus = 'awaiting_op' if remaining else 'idle'
        return OperationResolution(
            operation=settled,
            message=message,
            status=status,
            now=now,
        )


# ---------------------------------------------------------------------------
# 内部辅助
# ---------------------------------------------------------------------------
def _append_messages(
    current: Sequence[Message], messages: Sequence[Message]
) -> tuple[Message, ...]:
    appended = list(current)
    next_seq = max((item.seq for item in appended), default=0) + 1
    for message in messages:
        appended.append(replace(message, seq=next_seq))
        next_seq += 1
    return tuple(appended)


def _replace_operations(
    current: Sequence[Operation], updates: Sequence[Operation]
) -> tuple[Operation, ...]:
    replacements = {
        operation.operation_id: operation for operation in updates
    }
    return tuple(
        replacements.get(operation.operation_id, operation)
        for operation in current
    )


def _tool_content(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        dict(payload), ensure_ascii=False, sort_keys=True, separators=(',', ':')
    )
