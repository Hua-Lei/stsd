'''Agent 端口读写用的数据记录。

Agent 不引用 Access、用例库、Task 与结果系统的读模型；它自己定义需要的
形状，由 ``stsd.integration.agent`` 里的适配器在边界上映射。这些记录是
不可变的普通 DTO，没有业务方法。
'''

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from stsd.shared.implementation import Implementation

SectionNodeType = Literal['section', 'testpoint']
ProjectDocumentKind = Literal['requirements', 'openapi']


@dataclass(frozen=True)
class ProjectInfo:
    '''项目的轻量概览，用于确认归属和装配环境快照。'''

    project_id: str
    name: str


@dataclass(frozen=True)
class ProjectDocument:
    '''项目版本附带的一份文档。'''

    doc_id: str
    name: str
    kind: ProjectDocumentKind
    text: str


@dataclass(frozen=True)
class ProjectDocumentSummary:
    '''文档目录项：不含正文，只给字数。'''

    doc_id: str
    name: str
    kind: ProjectDocumentKind
    char_count: int


@dataclass(frozen=True)
class ScopeItemRecord:
    '''本轮纳入测试范围的条目。'''

    kind: str
    ref: str
    title: str = ''
    note: str = ''


@dataclass(frozen=True)
class ExclusionItemRecord:
    '''本轮排除项及原因。'''

    target: str
    reason: str = ''


@dataclass(frozen=True)
class VersionScopeRecord:
    '''项目版本的本轮测试范围与排除项快照。'''

    summary: str = ''
    in_scope: tuple[ScopeItemRecord, ...] = ()
    exclusions: tuple[ExclusionItemRecord, ...] = ()


@dataclass(frozen=True)
class DocumentLookupResult:
    '''按 doc_id 读取文档的结果。

    区分“版本不存在”“文档不存在”与“读到文档”：``version_exists`` 为
    False 时由调用方折叠成 ``PROJECT_VERSION_NOT_FOUND``；为 True 且
    ``document`` 为 None 表示版本存在但该 doc_id 没有文档。
    '''

    version_exists: bool
    document: ProjectDocument | None = None


@dataclass(frozen=True)
class SectionNode:
    '''用例树节点。测试点节点带最新修订信息，浏览树不必逐个查详情。'''

    node_type: SectionNodeType
    node_id: str
    parent_id: str | None
    name: str
    latest_revision_ver: int | None = None
    latest_revision_status: str | None = None
    latest_frozen_revision_ver: int | None = None
    requirement_ids: tuple[str, ...] = ()
    category: str | None = None


@dataclass(frozen=True)
class RevisionDetail:
    '''一条测试点修订的读模型；``implementation`` 只是声明。'''

    testpoint_id: str
    project_id: str
    revision_ver: int
    name: str
    description: str
    implementation: Implementation | None
    proj_ver: str
    status: str
    testpoint_deleted: bool
    requirements: tuple[Mapping[str, Any], ...] = ()
    spec: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class RunResult:
    '''一次运行里某条修订的结论。'''

    testpoint_id: str
    revision_ver: int
    status: str
    output: str
    duration_ms: float


@dataclass(frozen=True)
class RunSummary:
    '''一次任务执行的汇总。'''

    run_id: str
    task_id: str
    received_at: str | None
    counts: dict[str, int]


@dataclass(frozen=True)
class RunDetail(RunSummary):
    '''一次任务执行的汇总与逐条结论。'''

    results: tuple[RunResult, ...] = ()


@dataclass(frozen=True)
class TrialOutcome:
    '''单条修订试跑的直接结论，不属于任何任务。'''

    status: str
    output: str
    duration_ms: float = 0.0
