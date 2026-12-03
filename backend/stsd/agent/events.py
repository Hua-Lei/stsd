'''一轮模型循环对外产出的流事件。

HTTP 层按 ``docs/modules/agent/stream.md`` 把这些对象翻译成 SSE 帧；
``StartSession`` 与 ``Chat`` 的同步形态把它们收干，只返回最终的
``SessionView``。``TurnFailed`` 总是本轮最后一项。
'''

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from stsd.agent.state import SessionStatus
from stsd.agent.views import OperationView


@dataclass(frozen=True)
class SessionStarted:
    '''每条流的第一帧：本次流关联的会话与当前状态。'''

    session_id: str
    project_id: str
    status: SessionStatus


@dataclass(frozen=True)
class ThinkingDelta:
    '''模型思考过程增量。'''

    delta: str


@dataclass(frozen=True)
class MessageDelta:
    '''Agent 回复正文增量。'''

    delta: str


@dataclass(frozen=True)
class ToolCallNotice:
    '''只读工具执行通知；arguments 已解析成对象。'''

    tool_call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class OperationCreated:
    '''写工具被拦截为待审批操作。'''

    operation: OperationView


@dataclass(frozen=True)
class TurnDone:
    '''本轮正常结束，会话状态与仍待审批的操作一并交回前端。'''

    session_id: str
    status: SessionStatus
    pending_operation_ids: tuple[str, ...]


@dataclass(frozen=True)
class TurnFailed:
    '''本轮因模型故障提前结束；会话已回退到 idle。'''

    code: str
    message: str


AgentEvent = (
    SessionStarted
    | ThinkingDelta
    | MessageDelta
    | ToolCallNotice
    | OperationCreated
    | TurnDone
    | TurnFailed
)
