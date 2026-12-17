'''Access 领域模型。

Access 是平台的基础支撑：它持有用户、项目、项目版本及其文档、项目成员。

'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from stsd.access.domain.errors import InvalidArgument
from stsd.shared.env_config import (
    EnvironmentConfig,
    ProjectEnvironments,
)

DocumentKind = Literal['requirements', 'openapi']
DOCUMENT_KINDS: tuple[DocumentKind, ...] = ('requirements', 'openapi')

ScopeItemKind = Literal['requirement', 'endpoint', 'other']
SCOPE_ITEM_KINDS: tuple[ScopeItemKind, ...] = (
    'requirement',
    'endpoint',
    'other',
)

_SCOPE_REF_MAX_LEN = 200
_SCOPE_TITLE_MAX_LEN = 200
_SCOPE_NOTE_MAX_LEN = 1000
_SCOPE_SUMMARY_MAX_LEN = 4000

REQUIREMENTS_MAX_CHARS = 20_000
'''单份需求文档的提交字数上限。'''


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex


@dataclass(frozen=True)
class UserInfo:
    '''创建用户时提供的信息；密码只用于计算哈希，不进入读模型。'''

    name: str
    password: str = field(repr=False)
    email: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise InvalidArgument('user name must not be empty')
        if not isinstance(self.password, str) or not self.password:
            raise InvalidArgument('user password must not be empty')
        if self.email is not None and not isinstance(self.email, str):
            raise InvalidArgument('user email must be a string or None')


@dataclass(frozen=True)
class Document:
    '''项目版本附带的一份文档；同一版本下由 ``doc_id`` 唯一标识。'''

    kind: DocumentKind
    text: str
    doc_id: str = field(default_factory=new_id)
    name: str = ''

    def __post_init__(self) -> None:
        if self.kind not in DOCUMENT_KINDS:
            raise InvalidArgument(
                f'document kind must be one of {DOCUMENT_KINDS}, '
                f'got {self.kind!r}'
            )
        if not isinstance(self.text, str) or not self.text.strip():
            raise InvalidArgument('document text must not be empty')
        if not isinstance(self.doc_id, str) or not self.doc_id.strip():
            raise InvalidArgument('document doc_id must not be empty')
        if not isinstance(self.name, str):
            raise InvalidArgument('document name must be a string')
        stripped_name = self.name.strip()
        object.__setattr__(self, 'name', stripped_name or self.kind)


@dataclass
class User:
    user_id: str
    name: str
    email: str | None
    password_hash: str = field(repr=False)
    created_by: str
    created_at: datetime


@dataclass
class Project:
    project_id: str
    name: str
    created_by: str
    created_at: datetime
    web_config: ProjectEnvironments = field(
        default_factory=ProjectEnvironments
    )

    def replace_environments(
        self, environments: ProjectEnvironments
    ) -> None:
        if not isinstance(environments, ProjectEnvironments):
            raise InvalidArgument(
                'web_config must be a ProjectEnvironments'
            )
        self.web_config = environments

    def add_environment(
        self, environment: EnvironmentConfig, *, set_default: bool = False
    ) -> None:
        self.web_config = self.web_config.add(
            environment, set_default=set_default
        )

    def update_environment(
        self,
        env_id: str,
        incoming: EnvironmentConfig,
        *,
        set_default: bool = False,
    ) -> None:
        self.web_config = self.web_config.update(
            env_id, incoming, set_default=set_default
        )

    def remove_environment(self, env_id: str) -> None:
        self.web_config = self.web_config.remove(env_id)


@dataclass(frozen=True)
class ScopeItem:
    '''纳入本轮测试范围的一条条目：需求编号、接口或自定义场景。'''

    kind: ScopeItemKind = 'requirement'
    ref: str = ''
    title: str = ''
    note: str = ''

    def __post_init__(self) -> None:
        kind = self.kind
        if isinstance(kind, str):
            kind = kind.strip()  # type: ignore[assignment]
        if kind not in SCOPE_ITEM_KINDS:
            raise InvalidArgument(
                f'scope item kind must be one of {SCOPE_ITEM_KINDS}, '
                f'got {self.kind!r}'
            )
        if not isinstance(self.ref, str) or not self.ref.strip():
            raise InvalidArgument('scope item ref must not be empty')
        ref = self.ref.strip()
        if len(ref) > _SCOPE_REF_MAX_LEN:
            raise InvalidArgument(
                f'scope item ref exceeds {_SCOPE_REF_MAX_LEN} characters'
            )
        if not isinstance(self.title, str):
            raise InvalidArgument('scope item title must be a string')
        title = self.title.strip()
        if len(title) > _SCOPE_TITLE_MAX_LEN:
            raise InvalidArgument(
                f'scope item title exceeds {_SCOPE_TITLE_MAX_LEN} characters'
            )
        if not isinstance(self.note, str):
            raise InvalidArgument('scope item note must be a string')
        note = self.note.strip()
        if len(note) > _SCOPE_NOTE_MAX_LEN:
            raise InvalidArgument(
                f'scope item note exceeds {_SCOPE_NOTE_MAX_LEN} characters'
            )
        object.__setattr__(self, 'kind', kind)
        object.__setattr__(self, 'ref', ref)
        object.__setattr__(self, 'title', title)
        object.__setattr__(self, 'note', note)

    def to_dict(self) -> dict[str, Any]:
        return {
            'kind': self.kind,
            'ref': self.ref,
            'title': self.title,
            'note': self.note,
        }

    @classmethod
    def from_dict(cls, data: object) -> ScopeItem:
        if isinstance(data, cls):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('scope item must be an object')
        return cls(
            kind=data.get('kind', 'requirement'),  # type: ignore[arg-type]
            ref=data.get('ref', ''),  # type: ignore[arg-type]
            title=data.get('title', ''),  # type: ignore[arg-type]
            note=data.get('note', ''),  # type: ignore[arg-type]
        )


@dataclass(frozen=True)
class ExclusionItem:
    '''本轮明确排除的测试对象及原因。'''

    target: str
    reason: str = ''

    def __post_init__(self) -> None:
        if not isinstance(self.target, str) or not self.target.strip():
            raise InvalidArgument('exclusion target must not be empty')
        target = self.target.strip()
        if len(target) > _SCOPE_REF_MAX_LEN:
            raise InvalidArgument(
                f'exclusion target exceeds {_SCOPE_REF_MAX_LEN} characters'
            )
        if not isinstance(self.reason, str):
            raise InvalidArgument('exclusion reason must be a string')
        reason = self.reason.strip()
        if len(reason) > _SCOPE_NOTE_MAX_LEN:
            raise InvalidArgument(
                f'exclusion reason exceeds {_SCOPE_NOTE_MAX_LEN} characters'
            )
        object.__setattr__(self, 'target', target)
        object.__setattr__(self, 'reason', reason)

    def to_dict(self) -> dict[str, Any]:
        return {
            'target': self.target,
            'reason': self.reason,
        }

    @classmethod
    def from_dict(cls, data: object) -> ExclusionItem:
        if isinstance(data, cls):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('exclusion item must be an object')
        return cls(
            target=data.get('target', ''),  # type: ignore[arg-type]
            reason=data.get('reason', ''),  # type: ignore[arg-type]
        )


@dataclass(frozen=True)
class VersionScope:
    '''项目版本的本轮测试范围、纳入条目与排除项。'''

    summary: str = ''
    in_scope: tuple[ScopeItem, ...] = ()
    exclusions: tuple[ExclusionItem, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.summary, str):
            raise InvalidArgument('version scope summary must be a string')
        summary = self.summary.strip()
        if len(summary) > _SCOPE_SUMMARY_MAX_LEN:
            raise InvalidArgument(
                'version scope summary exceeds '
                f'{_SCOPE_SUMMARY_MAX_LEN} characters'
            )
        if isinstance(self.in_scope, (str, bytes)) or not isinstance(
            self.in_scope, Sequence
        ):
            raise InvalidArgument('version scope in_scope must be a sequence')
        if isinstance(self.exclusions, (str, bytes)) or not isinstance(
            self.exclusions, Sequence
        ):
            raise InvalidArgument(
                'version scope exclusions must be a sequence'
            )

        seen_scope: set[tuple[ScopeItemKind, str]] = set()
        normalized_scope: list[ScopeItem] = []
        for raw_item in self.in_scope:
            item = ScopeItem.from_dict(raw_item)
            key = (item.kind, item.ref.lower())
            if key in seen_scope:
                continue
            seen_scope.add(key)
            normalized_scope.append(item)

        seen_exclusions: set[str] = set()
        normalized_exclusions: list[ExclusionItem] = []
        for raw_excl in self.exclusions:
            excl = ExclusionItem.from_dict(raw_excl)
            key = excl.target.lower()
            if key in seen_exclusions:
                continue
            seen_exclusions.add(key)
            normalized_exclusions.append(excl)

        object.__setattr__(self, 'summary', summary)
        object.__setattr__(self, 'in_scope', tuple(normalized_scope))
        object.__setattr__(self, 'exclusions', tuple(normalized_exclusions))

    @property
    def is_empty(self) -> bool:
        return (
            not self.summary
            and not self.in_scope
            and not self.exclusions
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            'summary': self.summary,
            'in_scope': [item.to_dict() for item in self.in_scope],
            'exclusions': [item.to_dict() for item in self.exclusions],
        }

    @classmethod
    def from_dict(cls, data: object) -> VersionScope:
        if data is None:
            return cls()
        if isinstance(data, cls):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('version scope must be an object or None')
        raw_in_scope = data.get('in_scope')
        raw_exclusions = data.get('exclusions')
        return cls(
            summary=data.get('summary', '') or '',  # type: ignore[arg-type]
            in_scope=() if raw_in_scope is None else raw_in_scope,  # type: ignore[arg-type]
            exclusions=() if raw_exclusions is None else raw_exclusions,  # type: ignore[arg-type]
        )


@dataclass
class ProjectVersion:
    '''项目的一个版本；版本号添加后不可修改，其文档可以替换或删除。'''

    project_id: str
    proj_ver: str
    docs: tuple[Document, ...]
    created_by: str
    created_at: datetime
    scope: VersionScope = field(default_factory=VersionScope)


@dataclass
class ProjectMember:
    project_id: str
    user_id: str
    added_by: str
    added_at: datetime
