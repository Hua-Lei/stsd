'''Agent 的运行时配置与依赖打包。

``AgentSettings`` 是模块自己的运行时参数（模型步数与上下文/工具响应阈值），
``AgentDeps`` 把外部端口与配置收在一起，由组装根构造并交给每个用例。
两者都不可变，测试可以只替换其中一项。
'''

from __future__ import annotations

from dataclasses import dataclass, field

from stsd.agent.errors import InvalidArgument
from stsd.agent.ports import (
    EnvironmentReader,
    EnvironmentWriter,
    LibraryReader,
    LibraryWriter,
    LLMClient,
    ProjectContextReader,
    RunReader,
    ScopeWriter,
    TaskWriter,
    TrialRunner,
)


@dataclass(frozen=True)
class AgentSettings:
    '''一轮模型循环与上下文装配的阈值。

    ``docs_char_limit`` 用于说明性文档内联阈值与单个工具响应的兜底保护；
    超过阈值时显式提示按 doc_id 读取或标记 truncated，不做静默截断。
    '''

    max_steps: int = 10
    inline_reference_limit: int = 5
    docs_char_limit: int = 20_000
    tool_output_char_limit: int = 4_000
    stale_turn_seconds: float = 300.0

    def __post_init__(self) -> None:
        for name in ('max_steps', 'inline_reference_limit'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise InvalidArgument(f'{name} must be a positive integer')
        for name in ('docs_char_limit', 'tool_output_char_limit'):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 200
            ):
                raise InvalidArgument(f'{name} must be an integer >= 200')
        if (
            isinstance(self.stale_turn_seconds, bool)
            or not isinstance(self.stale_turn_seconds, (int, float))
            or self.stale_turn_seconds <= 0
        ):
            raise InvalidArgument('stale_turn_seconds must be positive')


@dataclass(frozen=True)
class AgentDeps:
    '''Agent 用例的外部依赖。

    ``trials`` 可选：没有接入执行器时，会话里不挂试跑工具；``environments``
    与 ``environment_writer`` 分别提供环境读取与审批写入能力。
    '''

    projects: ProjectContextReader
    library: LibraryReader
    runs: RunReader
    writer: LibraryWriter
    tasks: TaskWriter
    llm: LLMClient
    settings: AgentSettings = field(default_factory=AgentSettings)
    trials: TrialRunner | None = None
    environments: EnvironmentReader | None = None
    environment_writer: EnvironmentWriter | None = None
    scope_writer: ScopeWriter | None = None
