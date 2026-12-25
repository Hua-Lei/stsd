'''Agent 的外部端口定义。

Agent 自己定义只读端口、用例库/任务写端口和模型端口：

* 跨模块端口的实现放在 ``stsd.integration.agent``，由组装根注入；
* ``LLMClient`` 的实现放在 ``stsd.agent.adapters.llm``。

端口只接收业务字段，不暴露对方模块的会话、工作单元或读模型类型；对方模块
的业务错误由适配器折叠成 ``ToolFailure``，Agent 不 import 它们的错误类型。
'''

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from stsd.agent.records import (
    DocumentLookupResult,
    ProjectDocument,
    ProjectDocumentSummary,
    ProjectInfo,
    RevisionDetail,
    RunDetail,
    RunSummary,
    SectionNode,
    TrialOutcome,
    VersionScopeRecord,
)

LLMRole = Literal['system', 'user', 'assistant', 'tool']


# ---------------------------------------------------------------------------
# 模型侧形状
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LLMToolCall:
    '''模型发起的一次工具调用；``arguments`` 是模型给出的原始 JSON 文本。'''

    call_id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class LLMMessage:
    '''发往模型的一条消息。'''

    role: LLMRole
    content: str = ''
    tool_call_id: str | None = None
    tool_calls: tuple[LLMToolCall, ...] = ()


@dataclass(frozen=True)
class LLMToolSpec:
    '''一个工具的函数声明。'''

    name: str
    description: str
    parameters: Mapping[str, Any]


@dataclass(frozen=True)
class LLMRequest:
    '''一次模型请求：完整消息上下文、可用工具与所属会话作用域。'''

    messages: tuple[LLMMessage, ...]
    tools: tuple[LLMToolSpec, ...]
    project_id: str = ''
    actor_id: str = ''


@dataclass(frozen=True)
class LLMTextDelta:
    '''回复正文增量。'''

    delta: str


@dataclass(frozen=True)
class LLMThinkingDelta:
    '''思考过程增量；只有开启思考模式的模型会产生。'''

    delta: str


@dataclass(frozen=True)
class LLMCompleted:
    '''一轮模型输出结束；``tool_calls`` 为空表示这是最终自然语言回复。'''

    text: str
    tool_calls: tuple[LLMToolCall, ...] = ()
    model: str | None = None


LLMEvent = LLMTextDelta | LLMThinkingDelta | LLMCompleted


class LLMClient(Protocol):
    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        '''流式产生一轮模型输出。

        上游超时、鉴权失败或响应不合法时抛
        ``stsd.agent.errors.LLMProviderError``。
        '''
        ...


# ---------------------------------------------------------------------------
# 跨模块只读端口
# ---------------------------------------------------------------------------
class ProjectContextReader(Protocol):
    def get_project(self, project_id: str) -> ProjectInfo | None:
        '''项目存在返回概览，不存在返回 ``None``。'''
        ...

    def list_versions(self, project_id: str) -> tuple[str, ...]:
        '''项目版本号列表；项目不存在时返回空元组。'''
        ...

    def get_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocument, ...] | None:
        '''某版本的文档原文；项目或版本不存在返回 ``None``。'''
        ...

    def list_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocumentSummary, ...] | None:
        '''某版本的文档目录；项目或版本不存在返回 ``None``。'''
        ...

    def get_version_doc(
        self, project_id: str, proj_ver: str, doc_id: str
    ) -> DocumentLookupResult:
        '''按 doc_id 读取某版本的一份文档。'''
        ...

    def get_version_scope(
        self, project_id: str, proj_ver: str
    ) -> VersionScopeRecord | None:
        '''读取某版本的本轮范围与排除项；版本不存在返回 ``None``。'''
        ...


class LibraryReader(Protocol):
    def get_section_tree(
        self, project_id: str, section_id: str | None
    ) -> tuple[SectionNode, ...] | None:
        '''某目录下未删除的直接子节点；不是本项目的目录返回 ``None``。

        ``section_id`` 为空表示项目根；节点不存在或不是目录时也返回
        ``None``。
        '''
        ...

    def find_section_path(
        self, project_id: str, section_id: str
    ) -> tuple[str, ...] | None:
        '''从根到该目录的名称路径；不存在或不是目录返回 ``None``。'''
        ...

    def get_testpoint_latest(
        self, project_id: str, testpoint_id: str
    ) -> RevisionDetail | None:
        '''测试点的最新修订（草稿或已冻结）；不存在或跨项目返回 ``None``。'''
        ...

    def get_testpoint_detail(
        self, project_id: str, testpoint_id: str, revision_ver: int
    ) -> RevisionDetail | None:
        '''指定修订的详情；不存在或跨项目返回 ``None``。'''
        ...

    def get_implementation_files(
        self, testpoint_id: str, revision_ver: int
    ) -> Mapping[str, str] | None:
        '''某修订实现包内路径到文件内容的映射；取不到返回 ``None``。'''
        ...


class RunReader(Protocol):
    def get_run(self, project_id: str, run_id: str) -> RunDetail | None:
        '''一次任务执行的记录；运行不属于该项目时返回 ``None``。'''
        ...

    def list_runs(
        self,
        project_id: str,
        task_id: str | None = None,
        limit: int = 50,
    ) -> tuple[RunSummary, ...]:
        '''项目内的执行记录，按接收时间倒序。'''
        ...


# ---------------------------------------------------------------------------
# 用例库写端口与执行器试跑端口
# ---------------------------------------------------------------------------
class LibraryWriter(Protocol):
    '''审批通过后才调用的用例库写端口。

    各方法按审批后的载荷执行写入，返回写进工具回执的实体标识；对方模块的
    业务错误（如目录已被删除、修订已冻结）由实现折叠成
    ``stsd.agent.errors.ToolFailure`` 抛出。
    '''

    def create_section(
        self,
        actor_id: str,
        project_id: str,
        parent_id: str | None,
        name: str,
    ) -> dict[str, Any]:
        ...

    def add_testpoint(
        self,
        actor_id: str,
        project_id: str,
        section_id: str,
        name: str,
        proj_ver: str,
        description: str,
        requirements: Sequence[Mapping[str, Any]] = (),
        spec: Mapping[str, Any] | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        ...

    def revise_testpoint(
        self,
        actor_id: str,
        testpoint_id: str,
        proj_ver: str,
        name: str,
        description: str,
        requirements: Sequence[Mapping[str, Any]] = (),
        spec: Mapping[str, Any] | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        ...

    def set_implementation(
        self,
        actor_id: str,
        testpoint_id: str,
        revision_ver: int,
        implementation: Mapping[str, Any],
        files: Mapping[str, str],
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        ...


class TaskWriter(Protocol):
    '''审批通过后才调用的任务规划写端口。

    ``add_items`` 的 ``pins`` 形如 ``{testpoint_id: revision_ver}``，要求每个
    测试点都显式钉选一个已冻结修订；任务模块的业务错误由实现折叠成
    ``stsd.agent.errors.ToolFailure``。
    '''

    def create_task(
        self,
        project_id: str,
        project_version: str,
        title: str | None,
    ) -> dict[str, Any]:
        ...

    def add_items(
        self,
        project_id: str,
        task_id: str,
        pins: Mapping[str, int],
    ) -> dict[str, Any]:
        ...


class EnvironmentReader(Protocol):
    '''只读端口：列出项目环境配置（敏感值脱敏），供 Agent 选用 env_id。'''

    def list_environments(self, project_id: str) -> dict[str, Any]:
        '''返回 ``{"default_env_id": ..., "environments": [...]}``。'''
        ...


class EnvironmentWriter(Protocol):
    '''写端口：新增或更新项目环境结构配置（敏感字段自动置空或保留旧密文）。'''

    def upsert_environment(
        self,
        actor_id: str,
        project_id: str,
        *,
        env_id: str | None = None,
        name: str | None = None,
        target_version: str | None = None,
        base_url: str | None = None,
        allow_trial: bool | None = None,
        is_default: bool | None = None,
        variables: Mapping[str, Any] | None = None,
        hooks: Mapping[str, Any] | None = None,
        auth_profiles: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        '''新增或更新环境；凭据由适配器剥离后返回脱敏视图与待补填项。'''
        ...


class ScopeWriter(Protocol):
    '''审批通过后更新项目版本的测试范围与排除项。'''

    def update_version_scope(
        self,
        actor_id: str,
        project_id: str,
        proj_ver: str,
        *,
        summary: str,
        in_scope: Sequence[Mapping[str, Any]],
        exclusions: Sequence[Mapping[str, Any]],
    ) -> Mapping[str, Any]:
        '''更新版本范围；Access 错误由实现折叠成 ``ToolFailure``。'''
        ...


class TrialRunner(Protocol):
    '''可选的执行器试跑端口：在会话内同步验证一条修订的实现。'''

    def run_trial(
        self,
        actor_id: str,
        testpoint_id: str,
        revision_ver: int,
        env_id: str | None = None,
    ) -> TrialOutcome:
        '''同步试跑一条修订；执行器拒绝时由实现折叠成 ``ToolFailure``。'''
        ...
