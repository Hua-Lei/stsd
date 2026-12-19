'''Agent 服务层的命令与查询对象。

生成类写操作（``StartSession``、``Chat``）既支持同步返回完整读模型，也支持
以生成器形式产出流事件；命令本身只携带调用方必须提供的数据，工作单元、
端口和模型客户端由应用装配注入。
'''

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from stsd.agent.state import ContextReference


# ---------------------------------------------------------------------------
# 写命令
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StartSession:
    '''创建会话并立即执行首轮模型循环。'''

    actor_id: str
    project_id: str
    prompt: str
    references: Sequence[ContextReference] = ()


@dataclass(frozen=True)
class Chat:
    '''在已有会话中追加用户指令并执行新一轮模型循环。'''

    actor_id: str
    session_id: str
    prompt: str
    references: Sequence[ContextReference] = ()


DecisionAction = Literal['approve', 'discard']


@dataclass(frozen=True)
class OperationDecision:
    '''对一条 pending 操作的决议。'''

    operation_id: str
    action: DecisionAction


@dataclass(frozen=True)
class ResolveOperations:
    '''对同一会话内的一条或多条 pending 操作提交审批决议。'''

    actor_id: str
    session_id: str
    decisions: Sequence[OperationDecision]


@dataclass(frozen=True)
class CancelSession:
    '''主动取消当前运行中的轮次并解除会话锁定。'''

    actor_id: str
    session_id: str


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GetLLMConfig:
    '''读取某个项目成员自己的模型连接配置。'''

    project_id: str
    actor_id: str


@dataclass(frozen=True)
class UpdateLLMConfig:
    '''更新某个项目成员自己的模型连接配置。

    ``api_key`` 为 ``None`` 时保留服务端已保存的密钥，空字符串表示清除；
    ``max_tokens`` / ``timeout`` 为 ``None`` 时保留当前值。
    '''

    project_id: str
    actor_id: str
    protocol: str = 'openai'
    model: str = ''
    base_url: str | None = None
    api_key: str | None = None
    max_tokens: int | None = None
    timeout: float | None = None


# ---------------------------------------------------------------------------
# 读请求
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GetSession:
    actor_id: str
    session_id: str


@dataclass(frozen=True)
class GetSessionProject:
    '''读取会话所属项目；只用于入口层解析资源权限。'''

    session_id: str


@dataclass(frozen=True)
class ListSessions:
    actor_id: str
    project_id: str
