'''仅追加短事务存储。

``AgentStore`` 基于 SQLAlchemy Core 直接管理 ``agent_sessions``、
``agent_messages``、``agent_operations`` 三张表。每次读写都开一个独立短事务：
``acquire_turn`` 进入新一轮，长耗时模型流与只读查询在事务外执行，
``complete_turn`` / ``abort_turn`` 再用另一个短事务收尾；审批写库同样被夹在
两个短事务之间，严禁在持有数据库事务锁期间调用外部模型。

会话与操作在库里只追加：消息按 ``seq`` 增长，操作状态单向变化。普通轮次
不需要跨表原子迁移之外的东西；审批的并发控制用 ``claimed_at`` 条件 UPDATE
抢占，进程异常退出后由 ``recover_interrupted`` 回收。
'''

from __future__ import annotations

import json
import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Column,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    delete,
    func,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from stsd.agent.errors import (
    OperationNotFound,
    SessionBusy,
    SessionNotFound,
)
from stsd.agent.state import (
    ContextReference,
    IdFactory,
    Message,
    Operation,
    OperationOutcome,
    SessionState,
    SessionStatus,
    ToolCall,
)

logger = logging.getLogger(__name__)

metadata = MetaData()

agent_sessions = Table(
    'agent_sessions', metadata,
    Column('session_id', String, primary_key=True),
    Column('project_id', String, nullable=False, index=True),
    Column('actor_id', String, nullable=False, index=True),
    Column('title', String, nullable=False),
    Column('status', String, nullable=False),
    Column('created_at', DateTime, nullable=False),
    Column('updated_at', DateTime, nullable=False),
    CheckConstraint(
        "status IN ('idle', 'running', 'awaiting_op')",
        name='ck_agent_sessions_status',
    ),
)

agent_messages = Table(
    'agent_messages', metadata,
    Column('message_id', String, primary_key=True),
    Column(
        'session_id',
        String,
        ForeignKey('agent_sessions.session_id', ondelete='CASCADE'),
        nullable=False,
    ),
    Column('seq', Integer, nullable=False),
    Column('role', String, nullable=False),
    Column('content', Text, nullable=False, default=''),
    Column('tool_call_id', String),
    Column('tool_calls', Text),
    Column('references', Text),
    Column('created_at', DateTime, nullable=False),
    UniqueConstraint('session_id', 'seq', name='uq_agent_messages_seq'),
    CheckConstraint(
        "role IN ('user', 'assistant', 'tool')",
        name='ck_agent_messages_role',
    ),
)

agent_operations = Table(
    'agent_operations', metadata,
    Column('operation_id', String, primary_key=True),
    Column(
        'session_id',
        String,
        ForeignKey('agent_sessions.session_id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    ),
    Column('kind', String, nullable=False),
    Column('status', String, nullable=False),
    Column('payload', Text, nullable=False),
    Column('tool_call_id', String, nullable=False),
    Column('result', Text),
    Column('error_code', String),
    Column('error_message', Text),
    Column('created_at', DateTime, nullable=False),
    Column('decided_at', DateTime),
    Column('claimed_at', DateTime),
    Column('model', String),
    Column('prompt_version', String),
    CheckConstraint(
        "kind IN ('create_section', 'add_testpoint', 'revise_testpoint', "
        "'set_implementation', 'create_task', 'add_task_items', "
        "'upsert_project_environment', 'update_version_scope')",
        name='ck_agent_operations_kind',
    ),
    CheckConstraint(
        "status IN ('pending', 'approved', 'discarded')",
        name='ck_agent_operations_status',
    ),
)


# ---------------------------------------------------------------------------
# 值转换
# ---------------------------------------------------------------------------
def _db_time(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC).replace(tzinfo=None)


def _domain_time(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _json(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(',', ':')
    )


def _encode_tool_calls(calls: Sequence[ToolCall]) -> str | None:
    if not calls:
        return None
    return _json([call.to_dict() for call in calls])


def _decode_tool_calls(value: str | None) -> tuple[ToolCall, ...]:
    if not value:
        return ()
    return tuple(ToolCall.from_dict(item) for item in json.loads(value))


def _encode_references(
    references: Sequence[ContextReference],
) -> str | None:
    if not references:
        return None
    return _json([reference.to_dict() for reference in references])


def _decode_references(
    value: str | None,
) -> tuple[ContextReference, ...]:
    if not value:
        return ()
    return tuple(
        ContextReference.from_dict(item) for item in json.loads(value)
    )


def _encode_mapping(value: Any) -> str | None:
    if value is None:
        return None
    return _json(dict(value))


def _decode_mapping(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return json.loads(value)


def _message_row(message: Message, session_id: str) -> dict[str, Any]:
    return {
        'session_id': session_id,
        'message_id': message.message_id,
        'seq': message.seq,
        'role': message.role,
        'content': message.content,
        'tool_call_id': message.tool_call_id,
        'tool_calls': _encode_tool_calls(message.tool_calls),
        'references': _encode_references(message.references),
        'created_at': _db_time(message.created_at),
    }


def _message_from_row(row: Any) -> Message:
    return Message(
        message_id=row.message_id,
        seq=row.seq,
        role=row.role,
        content=row.content,
        created_at=_domain_time(row.created_at),
        tool_call_id=row.tool_call_id,
        tool_calls=_decode_tool_calls(row.tool_calls),
        references=_decode_references(row.references),
    )


def _operation_row(operation: Operation) -> dict[str, Any]:
    return {
        'operation_id': operation.operation_id,
        'session_id': operation.session_id,
        'kind': operation.kind,
        'status': operation.status,
        'payload': _encode_mapping(operation.payload),
        'tool_call_id': operation.tool_call_id,
        'result': _encode_mapping(operation.result),
        'error_code': operation.error_code,
        'error_message': operation.error_message,
        'created_at': _db_time(operation.created_at),
        'decided_at': _db_time(operation.decided_at),
        'model': operation.model,
        'prompt_version': operation.prompt_version,
    }


def _operation_from_row(row: Any) -> Operation:
    return Operation(
        operation_id=row.operation_id,
        session_id=row.session_id,
        kind=row.kind,
        status=row.status,
        payload=_decode_mapping(row.payload) or {},
        tool_call_id=row.tool_call_id,
        created_at=_domain_time(row.created_at),
        result=_decode_mapping(row.result),
        error_code=row.error_code,
        error_message=row.error_message,
        decided_at=_domain_time(row.decided_at),
        model=getattr(row, 'model', None),
        prompt_version=getattr(row, 'prompt_version', None),
    )


def _session_row(state: SessionState) -> dict[str, Any]:
    return {
        'session_id': state.session_id,
        'project_id': state.project_id,
        'actor_id': state.actor_id,
        'title': state.title,
        'status': state.status,
        'created_at': _db_time(state.created_at),
        'updated_at': _db_time(state.updated_at),
    }


def _session_from_row(
    row: Any,
    messages: Sequence[Message],
    operations: Sequence[Operation],
) -> SessionState:
    return SessionState(
        session_id=row.session_id,
        project_id=row.project_id,
        actor_id=row.actor_id,
        title=row.title,
        status=row.status,
        created_at=_domain_time(row.created_at),
        updated_at=_domain_time(row.updated_at),
        messages=tuple(messages),
        operations=tuple(operations),
    )


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------
class AgentStore:
    '''会话、消息与操作的短事务存储；不持有跨用例的事务。'''

    def __init__(
        self,
        session_factory: sessionmaker[OrmSession],
        *,
        immediate: bool = True,
    ) -> None:
        self._session_factory = session_factory
        self._immediate = immediate

    # ---- 事务边界 ---------------------------------------------------
    @contextmanager
    def _write(self) -> Iterator[OrmSession]:
        session = self._session_factory()
        try:
            bind = session.get_bind()
            if (
                self._immediate
                and bind is not None
                and bind.dialect.name == 'sqlite'
            ):
                session.execute(text('BEGIN IMMEDIATE'))
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def _read(self) -> Iterator[OrmSession]:
        session = self._session_factory()
        try:
            yield session
        finally:
            session.rollback()
            session.close()

    # ---- 读 ---------------------------------------------------------
    def get_session(self, session_id: str) -> SessionState | None:
        with self._read() as session:
            return self._load_session(session, session_id)

    def get_operation(self, operation_id: str) -> Operation | None:
        with self._read() as session:
            return self._load_operation(session, operation_id)

    def list_sessions(
        self, project_id: str, actor_id: str
    ) -> list[SessionState]:
        '''只取会话标量列，不装载消息与操作；供列表投影使用。'''

        with self._read() as session:
            rows = session.execute(
                select(agent_sessions)
                .where(
                    agent_sessions.c.project_id == project_id,
                    agent_sessions.c.actor_id == actor_id,
                )
                .order_by(
                    agent_sessions.c.updated_at.desc(),
                    agent_sessions.c.session_id,
                )
            )
            return [_session_from_row(row, (), ()) for row in rows]

    def has_claimed(self, session_id: str) -> bool:
        with self._read() as session:
            return self._has_claimed(session, session_id)

    # ---- 写 ---------------------------------------------------------
    def create_session(self, state: SessionState) -> None:
        with self._write() as session:
            self._insert_session(session, state)

    def save_state(
        self, previous: SessionState | None, current: SessionState
    ) -> None:
        '''通用差量保存；轮次与审批各自的短事务方法也走这里。'''

        with self._write() as session:
            self._save_state(session, previous, current)

    def acquire_turn(
        self,
        session_id: str,
        prompt: str,
        references: Sequence[ContextReference],
        *,
        user_message_id: str,
        now: datetime,
        new_id: IdFactory,
    ) -> SessionState:
        '''进入新一轮：校验会话、作废遗留操作、追加用户消息并置 running。

        整个过程在一个短事务里完成；长耗时模型流不在事务内。
        '''

        with self._write() as session:
            state = self._load_session(session, session_id)
            if state is None:
                raise SessionNotFound(session_id)
            state.ensure_not_running()
            if self._has_claimed(session, session_id):
                raise SessionBusy(session_id)
            transition = state.begin_turn(
                prompt,
                references,
                user_message_id=user_message_id,
                now=now,
                new_id=new_id,
            )
            current = transition.apply(state)
            self._save_state(session, state, current)
            return current

    def complete_turn(
        self,
        session_id: str,
        messages: Sequence[Message],
        operations: Sequence[Operation],
        *,
        now: datetime,
    ) -> SessionState:
        '''收尾一轮：追加本轮产物并决定 idle / awaiting_op。'''

        with self._write() as session:
            state = self._load_session(session, session_id)
            if state is None:
                raise SessionNotFound(session_id)
            transition = state.end_turn(
                messages, operations, failed=False, now=now
            )
            current = transition.apply(state)
            self._save_state(session, state, current)
            return current

    def abort_turn(
        self,
        session_id: str,
        messages: Sequence[Message],
        *,
        now: datetime,
    ) -> SessionState:
        '''模型/工具异常收尾：保留已产生消息，会话退回 idle。'''

        with self._write() as session:
            state = self._load_session(session, session_id)
            if state is None:
                raise SessionNotFound(session_id)
            transition = state.end_turn(messages, failed=True, now=now)
            current = transition.apply(state)
            self._save_state(session, state, current)
            return current

    # ---- 审批并发控制 ----------------------------------------------
    def claim_operation(self, operation_id: str, *, now: datetime) -> bool:
        '''条件抢占 pending 操作；抢不到返回 False。'''

        with self._write() as session:
            result = session.execute(
                update(agent_operations)
                .where(
                    agent_operations.c.operation_id == operation_id,
                    agent_operations.c.status == 'pending',
                    agent_operations.c.claimed_at.is_(None),
                )
                .values(claimed_at=_db_time(now))
            )
            return result.rowcount == 1

    def release_claim(self, operation_id: str) -> None:
        with self._write() as session:
            session.execute(
                update(agent_operations)
                .where(agent_operations.c.operation_id == operation_id)
                .values(claimed_at=None)
            )

    def resolve_operation(
        self,
        operation_id: str,
        outcome: OperationOutcome,
        *,
        now: datetime,
        new_id: IdFactory,
    ) -> SessionState:
        '''把一条已抢占的操作决议落库，并追加对应的 tool 回执。'''

        with self._write() as session:
            operation = self._load_operation(session, operation_id)
            if operation is None:
                raise OperationNotFound(operation_id)
            state = self._load_session(session, operation.session_id)
            if state is None:
                raise SessionNotFound(operation.session_id)
            resolution = state.resolve_operation(
                operation_id, outcome, now=now, new_id=new_id
            )
            current = resolution.apply(state)
            self._save_state(session, state, current)
            return current

    def resume_turn(self, session_id: str, *, now: datetime) -> SessionState:
        '''审批决议完成后把会话置回 running，供引擎无缝续跑。'''

        with self._write() as session:
            state = self._load_session(session, session_id)
            if state is None:
                raise SessionNotFound(session_id)
            current = state.resume_turn(now=now).apply(state)
            self._save_state(session, state, current)
            return current

    def cancel_session(
        self, session_id: str, *, now: datetime
    ) -> SessionState:
        '''强制解除会话运行锁定，并清理该会话上的审批占位。'''

        with self._write() as session:
            state = self._load_session(session, session_id)
            if state is None:
                raise SessionNotFound(session_id)
            session.execute(
                update(agent_operations)
                .where(
                    agent_operations.c.session_id == session_id,
                    agent_operations.c.claimed_at.is_not(None),
                )
                .values(claimed_at=None)
            )
            if state.status != 'running':
                return state
            target: SessionStatus = (
                'awaiting_op' if state.pending_operations else 'idle'
            )
            session.execute(
                update(agent_sessions)
                .where(agent_sessions.c.session_id == session_id)
                .values(status=target, updated_at=_db_time(now))
            )
            return replace(state, status=target, updated_at=now)

    # ---- 恢复 -------------------------------------------------------
    def recover_interrupted(
        self,
        *,
        running_before: datetime | None = None,
        claims_before: datetime | None = None,
    ) -> tuple[int, int]:
        '''回收异常退出留下的 running 会话与操作占位。'''

        with self._write() as session:
            return self._reset_interrupted(
                session,
                running_before=running_before,
                claims_before=claims_before,
            )

    # ---- 内部：读取与转换 -------------------------------------------
    def _load_session(
        self, session: OrmSession, session_id: str
    ) -> SessionState | None:
        row = session.execute(
            select(agent_sessions).where(
                agent_sessions.c.session_id == session_id
            )
        ).first()
        if row is None:
            return None
        messages = [
            _message_from_row(item)
            for item in session.execute(
                select(agent_messages)
                .where(agent_messages.c.session_id == session_id)
                .order_by(agent_messages.c.seq)
            )
        ]
        operations = [
            _operation_from_row(item)
            for item in session.execute(
                select(agent_operations)
                .where(agent_operations.c.session_id == session_id)
                .order_by(
                    agent_operations.c.created_at,
                    agent_operations.c.operation_id,
                )
            )
        ]
        return _session_from_row(row, messages, operations)

    def _load_operation(
        self, session: OrmSession, operation_id: str
    ) -> Operation | None:
        row = session.execute(
            select(agent_operations).where(
                agent_operations.c.operation_id == operation_id
            )
        ).first()
        return _operation_from_row(row) if row is not None else None

    def _has_claimed(self, session: OrmSession, session_id: str) -> bool:
        count = session.execute(
            select(func.count())
            .select_from(agent_operations)
            .where(
                agent_operations.c.session_id == session_id,
                agent_operations.c.claimed_at.is_not(None),
            )
        ).scalar_one()
        return bool(count)

    # ---- 内部：差量写入 ---------------------------------------------
    def _save_state(
        self,
        session: OrmSession,
        previous: SessionState | None,
        current: SessionState,
    ) -> None:
        if previous is None:
            self._insert_session(session, current)
            return
        self._update_session(session, previous, current)
        self._append_messages(session, previous, current)
        self._save_operations(session, previous, current)

    def _insert_session(
        self, session: OrmSession, state: SessionState
    ) -> None:
        session.execute(
            agent_sessions.insert().values(**_session_row(state))
        )
        session.execute(
            agent_messages.insert(),
            [
                _message_row(message, state.session_id)
                for message in state.messages
            ],
        )
        if state.operations:
            session.execute(
                agent_operations.insert(),
                [_operation_row(operation) for operation in state.operations],
            )

    def _update_session(
        self,
        session: OrmSession,
        previous: SessionState,
        current: SessionState,
    ) -> None:
        if (
            previous.status == current.status
            and previous.title == current.title
            and previous.updated_at == current.updated_at
        ):
            return
        session.execute(
            update(agent_sessions)
            .where(agent_sessions.c.session_id == current.session_id)
            .values(
                status=current.status,
                title=current.title,
                updated_at=_db_time(current.updated_at),
            )
        )

    def _append_messages(
        self,
        session: OrmSession,
        previous: SessionState,
        current: SessionState,
    ) -> None:
        new_messages = current.messages[len(previous.messages):]
        if not new_messages:
            return
        session.execute(
            agent_messages.insert(),
            [
                _message_row(message, current.session_id)
                for message in new_messages
            ],
        )

    def _save_operations(
        self,
        session: OrmSession,
        previous: SessionState,
        current: SessionState,
    ) -> None:
        existing = {
            operation.operation_id: operation
            for operation in previous.operations
        }
        for operation in current.operations:
            old = existing.get(operation.operation_id)
            if old is None:
                session.execute(
                    agent_operations.insert().values(
                        **_operation_row(operation)
                    )
                )
                continue
            if not _operation_changed(old, operation):
                continue
            session.execute(
                update(agent_operations)
                .where(
                    agent_operations.c.operation_id
                    == operation.operation_id
                )
                .values(
                    **_operation_row(operation),
                    claimed_at=None,
                )
            )

    def _reset_interrupted(
        self,
        session: OrmSession,
        *,
        running_before: datetime | None,
        claims_before: datetime | None,
    ) -> tuple[int, int]:
        select_stmt = select(agent_sessions.c.session_id).where(
            agent_sessions.c.status == 'running'
        )
        if running_before is not None:
            select_stmt = select_stmt.where(
                agent_sessions.c.updated_at < _db_time(running_before)
            )
        matched_ids = list(session.execute(select_stmt).scalars())
        if matched_ids:
            awaiting_ids = set(
                session.execute(
                    select(agent_operations.c.session_id)
                    .where(
                        agent_operations.c.session_id.in_(matched_ids),
                        agent_operations.c.status == 'pending',
                    )
                    .distinct()
                ).scalars()
            )
            idle_ids = [sid for sid in matched_ids if sid not in awaiting_ids]
            if awaiting_ids:
                session.execute(
                    update(agent_sessions)
                    .where(agent_sessions.c.session_id.in_(awaiting_ids))
                    .values(status='awaiting_op')
                )
            if idle_ids:
                session.execute(
                    update(agent_sessions)
                    .where(agent_sessions.c.session_id.in_(idle_ids))
                    .values(status='idle')
                )
        sessions = len(matched_ids)
        claim_stmt = update(agent_operations).where(
            agent_operations.c.claimed_at.is_not(None)
        )
        if claims_before is not None:
            claim_stmt = claim_stmt.where(
                agent_operations.c.claimed_at < _db_time(claims_before)
            )
        operations = session.execute(
            claim_stmt.values(claimed_at=None)
        ).rowcount
        return sessions, operations


def _operation_changed(previous: Operation, current: Operation) -> bool:
    return (
        previous.status != current.status
        or previous.result != current.result
        or previous.error_code != current.error_code
        or previous.error_message != current.error_message
        or previous.decided_at != current.decided_at
    )


def purge_project(connection: Connection, project_id: str) -> None:
    '''清理项目下的 Agent 会话、消息与审批操作；不自行提交事务。'''

    session_ids = list(
        connection.scalars(
            select(agent_sessions.c.session_id).where(
                agent_sessions.c.project_id == project_id
            )
        )
    )
    if not session_ids:
        return
    connection.execute(
        delete(agent_operations).where(
            agent_operations.c.session_id.in_(session_ids)
        )
    )
    connection.execute(
        delete(agent_messages).where(
            agent_messages.c.session_id.in_(session_ids)
        )
    )
    connection.execute(
        delete(agent_sessions).where(
            agent_sessions.c.session_id.in_(session_ids)
        )
    )


# 供应用启动时升级旧库：SQLite 的 CHECK 约束不能 ALTER，只能重建表。
def upgrade_operation_kinds(engine: Engine) -> None:
    '''把旧库的 ``agent_operations`` 重建为支持新写工具的表。

    ``create_all`` 不会修改已存在的表，因此新增操作类型后旧库仍会拒绝
    插入。这里读取旧行、删除旧表并按当前元数据重建，再写回原数据。
    '''

    if engine.dialect.name != 'sqlite':
        return
    with engine.connect() as connection:
        schema_sql = connection.execute(
            text(
                "SELECT sql FROM sqlite_master "
                "WHERE type='table' AND name='agent_operations'"
            )
        ).scalar()
    if not schema_sql or "'update_version_scope'" in schema_sql:
        return
    with engine.begin() as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                text('SELECT * FROM agent_operations')
            ).mappings()
        ]
        connection.execute(text('DROP TABLE agent_operations'))
        agent_operations.create(bind=connection)
        if rows:
            columns = [column.name for column in agent_operations.columns]
            for row in rows:
                for column in columns:
                    row.setdefault(column, None)
                for column in (
                    'created_at',
                    'decided_at',
                    'claimed_at',
                ):
                    value = row.get(column)
                    if isinstance(value, str):
                        try:
                            row[column] = datetime.fromisoformat(value)
                        except ValueError:
                            pass
            connection.execute(agent_operations.insert(), rows)
        logger.warning(
            'upgraded agent_operations for new operation kinds (%s rows)',
            len(rows),
        )


def upgrade_schema(engine: Engine) -> None:
    '''给旧版 agent_operations 表补上模型与提示词版本列；重复执行安全。'''

    inspector = inspect(engine)
    if 'agent_operations' not in set(inspector.get_table_names()):
        return
    columns = {
        column['name']
        for column in inspector.get_columns('agent_operations')
    }
    statements: list[str] = []
    if 'model' not in columns:
        statements.append(
            'ALTER TABLE agent_operations ADD COLUMN model VARCHAR'
        )
    if 'prompt_version' not in columns:
        statements.append(
            'ALTER TABLE agent_operations ADD COLUMN prompt_version VARCHAR'
        )
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


# 供应用启动时一次性回收上一进程的残留。
def recover_interrupted(
    session_factory: sessionmaker[OrmSession],
) -> None:
    '''进程启动时回收上次退出留下的 running 会话与操作占位。'''

    store = AgentStore(session_factory)
    try:
        sessions, operations = store.recover_interrupted()
    except Exception:  # pragma: no cover - 表不存在等环境问题只记日志
        logger.exception('failed to recover interrupted agent sessions')
        return
    if sessions or operations:
        logger.warning(
            'recovered %s running agent session(s) and %s claimed operation(s)',
            sessions,
            operations,
        )
