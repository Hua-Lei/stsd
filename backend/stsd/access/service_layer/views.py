'''Access 的读模型。
这些对象由服务层在事务内投影出来，调用方可以在会话关闭后继续使用。
'''

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from stsd.access.domain.model import DocumentKind, ScopeItemKind


@dataclass(frozen=True)
class UserView:
    user_id: str
    name: str
    email: str | None


@dataclass(frozen=True)
class ProjectView:
    project_id: str
    name: str
    web_config: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class ProjectConfigView:
    '''内部读端口返回的明文 Web 配置；不直接暴露到 HTTP。'''

    project_id: str
    web_config: dict[str, Any]


@dataclass(frozen=True)
class ProjectEnvironmentView:
    '''单条环境配置的对外读模型；敏感值已脱敏。'''

    id: str
    name: str
    target_version: str
    base_url: str
    variables: dict[str, Any]
    hooks: dict[str, Any]
    allow_trial: bool
    auth_profiles: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProjectEnvironmentsView:
    default_env_id: str
    environments: tuple[ProjectEnvironmentView, ...]


@dataclass(frozen=True)
class ProjectMemberView:
    project_id: str
    user_id: str
    name: str
    email: str | None
    added_by: str
    added_at: datetime


@dataclass(frozen=True)
class RemoveProjectMemberResult:
    project_id: str
    user_id: str
    removed: bool


@dataclass(frozen=True)
class DeleteProjectResult:
    project_id: str
    deleted: bool


@dataclass(frozen=True)
class DocumentView:
    doc_id: str
    name: str
    kind: DocumentKind
    text: str


@dataclass(frozen=True)
class DocumentSummaryView:
    '''文档目录项：不含正文，只给字数。'''

    doc_id: str
    name: str
    kind: DocumentKind
    char_count: int


@dataclass(frozen=True)
class ScopeItemView:
    kind: ScopeItemKind
    ref: str
    title: str = ''
    note: str = ''


@dataclass(frozen=True)
class ExclusionItemView:
    target: str
    reason: str = ''


@dataclass(frozen=True)
class VersionScopeView:
    summary: str = ''
    in_scope: tuple[ScopeItemView, ...] = ()
    exclusions: tuple[ExclusionItemView, ...] = ()


@dataclass(frozen=True)
class ProjectVersionView:
    project_id: str
    proj_ver: str
    docs: tuple[DocumentView, ...]
    created_at: datetime
    scope: VersionScopeView = field(default_factory=VersionScopeView)
