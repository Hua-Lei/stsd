'''Agent 的读模型投影（纯函数）。

读接口返回不可变的只读对象，而不是会话快照本身。消息保留工具调用与引用
标识，让前端渲染对话气泡、工具卡片与引用标签时不必再查别的接口；展开后的
文档正文只进模型上下文，不进这里的消息。
'''

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from stsd.agent.adapters.config import LLMConnectionConfig
from stsd.agent.formatting import to_iso
from stsd.agent.state import (
    ContextReference,
    Message,
    Operation,
    SessionState,
    SessionStatus,
    ToolCall,
)


@dataclass(frozen=True)
class ToolCallView:
    '''assistant 消息里的一次工具调用；arguments 保留原始 JSON 文本。'''

    call_id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class MessageView:
    message_id: str
    role: str
    content: str
    created_at: str | None
    tool_call_id: str | None = None
    tool_calls: tuple[ToolCallView, ...] = ()
    references: tuple[ContextReference, ...] = ()


@dataclass(frozen=True)
class OperationView:
    operation_id: str
    session_id: str
    kind: str
    status: str
    payload: dict[str, Any]
    created_at: str | None
    result: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    model: str | None = None
    prompt_version: str | None = None


@dataclass(frozen=True)
class SessionView:
    session_id: str
    project_id: str
    actor_id: str
    title: str
    status: SessionStatus
    messages: tuple[MessageView, ...]
    operations: tuple[OperationView, ...]
    created_at: str | None
    updated_at: str | None


@dataclass(frozen=True)
class SessionSummary:
    session_id: str
    project_id: str
    title: str
    status: SessionStatus
    created_at: str | None
    updated_at: str | None


@dataclass(frozen=True)
class LLMConfigView:
    '''模型连接配置的读模型；密钥只给出是否设置与末四位。'''

    project_id: str
    protocol: str
    model: str
    base_url: str | None
    api_key_set: bool
    api_key_hint: str | None
    max_tokens: int
    timeout: float


def message_view(message: Message) -> MessageView:
    return MessageView(
        message_id=message.message_id,
        role=message.role,
        content=message.content,
        created_at=to_iso(message.created_at),
        tool_call_id=message.tool_call_id,
        tool_calls=tuple(_tool_call_view(call) for call in message.tool_calls),
        references=tuple(message.references),
    )


def operation_view(operation: Operation) -> OperationView:
    return OperationView(
        operation_id=operation.operation_id,
        session_id=operation.session_id,
        kind=operation.kind,
        status=operation.status,
        payload=dict(operation.payload),
        created_at=to_iso(operation.created_at),
        result=dict(operation.result) if operation.result is not None else None,
        error_code=operation.error_code,
        error_message=operation.error_message,
        model=operation.model,
        prompt_version=operation.prompt_version,
    )


def session_view(session: SessionState) -> SessionView:
    return SessionView(
        session_id=session.session_id,
        project_id=session.project_id,
        actor_id=session.actor_id,
        title=session.title,
        status=session.status,
        messages=tuple(message_view(item) for item in session.messages),
        operations=tuple(
            operation_view(item) for item in session.operations
        ),
        created_at=to_iso(session.created_at),
        updated_at=to_iso(session.updated_at),
    )


def session_summary(session: SessionState) -> SessionSummary:
    return SessionSummary(
        session_id=session.session_id,
        project_id=session.project_id,
        title=session.title,
        status=session.status,
        created_at=to_iso(session.created_at),
        updated_at=to_iso(session.updated_at),
    )


def llm_config_view(
    config: LLMConnectionConfig, *, project_id: str = ''
) -> LLMConfigView:
    api_key = config.api_key or ''
    return LLMConfigView(
        project_id=project_id,
        protocol=config.protocol,
        model=config.model,
        base_url=config.base_url,
        api_key_set=bool(api_key),
        api_key_hint=api_key[-4:] if len(api_key) >= 8 else None,
        max_tokens=config.max_tokens,
        timeout=config.timeout,
    )


def _tool_call_view(call: ToolCall) -> ToolCallView:
    return ToolCallView(
        call_id=call.call_id,
        name=call.name,
        arguments=call.arguments,
    )
