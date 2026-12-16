'''用例库领域模型。

用例树由两种节点构成：Section 是目录，只负责组织结构；测试点（TestPoint）
拥有一条按序号线性增长的修订历史。

修订由 ``(testpoint_id, revision_ver)`` 标识，``proj_ver`` 只说明这次修订
针对哪个项目版本写成，不参与标识。草稿修订可以原地修改名称、描述、需求关联、
结构化规格与实现；一旦冻结，内容与实现均不可变且不可撤销。
'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal, Self
from uuid import uuid4

from stsd.library.domain.errors import (
    ImplementationRequired,
    InvalidArgument,
    NodeDeleted,
    RevisionFrozen,
    RevisionNotFound,
)
from stsd.shared.implementation import Implementation

RevisionStatus = Literal['draft', 'frozen']
RevisionSource = Literal['manual', 'ai', 'ai_edited']
NodeType = Literal['section', 'testpoint']
TestCaseCategory = Literal[
    'normal', 'boundary', 'permission', 'exception', 'other'
]
TestCasePriority = Literal['P0', 'P1', 'P2', 'P3']

REVISION_SOURCES: tuple[RevisionSource, ...] = ('manual', 'ai', 'ai_edited')
TEST_CASE_CATEGORIES: tuple[TestCaseCategory, ...] = (
    'normal',
    'boundary',
    'permission',
    'exception',
    'other',
)
TEST_CASE_PRIORITIES: tuple[TestCasePriority, ...] = ('P0', 'P1', 'P2', 'P3')

_REQ_ID_MAX_LEN = 120
_REQ_TITLE_MAX_LEN = 200
_REQ_EXCERPT_MAX_LEN = 1000
_SPEC_FIELD_MAX_LEN = 4000


def now_utc() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid4().hex


@dataclass(frozen=True)
class RequirementRef:
    '''一条需求关联：用需求编号关联业务需求，可选指向版本需求文档及原文摘录。'''

    req_id: str
    doc_id: str | None = None
    title: str = ''
    excerpt: str = ''

    def __post_init__(self) -> None:
        if not isinstance(self.req_id, str) or not self.req_id.strip():
            raise InvalidArgument('requirement req_id must not be empty')
        req_id = self.req_id.strip()
        if len(req_id) > _REQ_ID_MAX_LEN:
            raise InvalidArgument(
                f'requirement req_id exceeds {_REQ_ID_MAX_LEN} characters'
            )
        if self.doc_id is not None and not isinstance(self.doc_id, str):
            raise InvalidArgument(
                'requirement doc_id must be a string or None'
            )
        doc_id = self.doc_id.strip() if self.doc_id is not None else None
        doc_id = doc_id or None
        if not isinstance(self.title, str):
            raise InvalidArgument('requirement title must be a string')
        title = self.title.strip()
        if len(title) > _REQ_TITLE_MAX_LEN:
            raise InvalidArgument(
                f'requirement title exceeds {_REQ_TITLE_MAX_LEN} characters'
            )
        if not isinstance(self.excerpt, str):
            raise InvalidArgument('requirement excerpt must be a string')
        excerpt = self.excerpt.strip()
        if len(excerpt) > _REQ_EXCERPT_MAX_LEN:
            raise InvalidArgument(
                f'requirement excerpt exceeds {_REQ_EXCERPT_MAX_LEN} characters'
            )
        object.__setattr__(self, 'req_id', req_id)
        object.__setattr__(self, 'doc_id', doc_id)
        object.__setattr__(self, 'title', title)
        object.__setattr__(self, 'excerpt', excerpt)

    def to_dict(self) -> dict[str, Any]:
        return {
            'req_id': self.req_id,
            'doc_id': self.doc_id,
            'title': self.title,
            'excerpt': self.excerpt,
        }

    @classmethod
    def from_dict(cls, data: object) -> RequirementRef:
        if isinstance(data, RequirementRef):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('requirement must be an object')
        return cls(
            req_id=data.get('req_id', ''),  # type: ignore[arg-type]
            doc_id=data.get('doc_id'),  # type: ignore[arg-type]
            title=data.get('title', ''),  # type: ignore[arg-type]
            excerpt=data.get('excerpt', ''),  # type: ignore[arg-type]
        )


@dataclass(frozen=True)
class TestCaseSpec:
    '''结构化测试用例要素：分类、优先级、目标接口、前置条件、请求参数、期望判据与清理。'''

    category: TestCaseCategory | None = None
    priority: TestCasePriority | None = None
    endpoint: str = ''
    preconditions: str = ''
    request_params: str = ''
    expected: str = ''
    cleanup: str = ''

    def __post_init__(self) -> None:
        category = self.category
        if isinstance(category, str):
            category = category.strip() or None  # type: ignore[assignment]
        if category is not None and category not in TEST_CASE_CATEGORIES:
            raise InvalidArgument(
                f'spec category must be one of {TEST_CASE_CATEGORIES}'
            )
        priority = self.priority
        if isinstance(priority, str):
            priority = priority.strip().upper() or None  # type: ignore[assignment]
        if priority is not None and priority not in TEST_CASE_PRIORITIES:
            raise InvalidArgument(
                f'spec priority must be one of {TEST_CASE_PRIORITIES}'
            )
        object.__setattr__(self, 'category', category)
        object.__setattr__(self, 'priority', priority)
        for field_name in (
            'endpoint',
            'preconditions',
            'request_params',
            'expected',
            'cleanup',
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str):
                raise InvalidArgument(f'spec {field_name} must be a string')
            stripped = value.strip()
            if len(stripped) > _SPEC_FIELD_MAX_LEN:
                raise InvalidArgument(
                    f'spec {field_name} exceeds {_SPEC_FIELD_MAX_LEN} characters'
                )
            object.__setattr__(self, field_name, stripped)

    @property
    def is_empty(self) -> bool:
        return (
            self.category is None
            and self.priority is None
            and not self.endpoint
            and not self.preconditions
            and not self.request_params
            and not self.expected
            and not self.cleanup
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            'category': self.category,
            'priority': self.priority,
            'endpoint': self.endpoint,
            'preconditions': self.preconditions,
            'request_params': self.request_params,
            'expected': self.expected,
            'cleanup': self.cleanup,
        }

    @classmethod
    def from_dict(cls, data: object) -> TestCaseSpec | None:
        if data is None:
            return None
        if isinstance(data, TestCaseSpec):
            return None if data.is_empty else data
        if not isinstance(data, Mapping):
            raise InvalidArgument('spec must be an object or None')
        spec = cls(
            category=data.get('category'),  # type: ignore[arg-type]
            priority=data.get('priority'),  # type: ignore[arg-type]
            endpoint=data.get('endpoint', ''),  # type: ignore[arg-type]
            preconditions=data.get('preconditions', ''),  # type: ignore[arg-type]
            request_params=data.get('request_params', ''),  # type: ignore[arg-type]
            expected=data.get('expected', ''),  # type: ignore[arg-type]
            cleanup=data.get('cleanup', ''),  # type: ignore[arg-type]
        )
        return None if spec.is_empty else spec


def normalize_requirements(
    value: object,
) -> tuple[RequirementRef, ...]:
    '''规范化需求关联序列，按 ``(req_id, doc_id)`` 去重并保持顺序。'''

    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise InvalidArgument('requirements must be a sequence')
    seen: set[tuple[str, str | None]] = set()
    normalized: list[RequirementRef] = []
    for item in value:
        ref = RequirementRef.from_dict(item)
        key = (ref.req_id, ref.doc_id)
        if key in seen:
            continue
        seen.add(key)
        normalized.append(ref)
    return tuple(normalized)


def normalize_spec(value: object) -> TestCaseSpec | None:
    '''规范化结构化测试规格；全空对象收敛为 ``None``。'''

    return TestCaseSpec.from_dict(value)


def _optional_clean_str(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidArgument('provenance field must be a string or None')
    cleaned = value.strip()
    return cleaned or None


def _parse_iso_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if not isinstance(value, str):
        raise InvalidArgument('timestamp must be an ISO datetime string or None')
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise InvalidArgument(f'invalid timestamp {value!r}') from exc
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _format_iso_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.isoformat()


@dataclass(frozen=True)
class RevisionEditEntry:
    '''一次草稿人工修改的轻量留痕。'''

    actor_id: str
    edited_at: datetime
    fields: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        actor = _optional_clean_str(self.actor_id)
        if not actor:
            raise InvalidArgument('edit entry actor_id must not be empty')
        edited_at = _parse_iso_datetime(self.edited_at)
        if edited_at is None:
            raise InvalidArgument('edit entry edited_at is required')
        normalized_fields = tuple(
            dict.fromkeys(
                item.strip()
                for item in self.fields
                if isinstance(item, str) and item.strip()
            )
        )
        object.__setattr__(self, 'actor_id', actor)
        object.__setattr__(self, 'edited_at', edited_at)
        object.__setattr__(self, 'fields', normalized_fields)

    def to_dict(self) -> dict[str, Any]:
        return {
            'actor_id': self.actor_id,
            'edited_at': _format_iso_datetime(self.edited_at),
            'fields': list(self.fields),
        }

    @classmethod
    def from_dict(cls, data: object) -> RevisionEditEntry:
        if isinstance(data, RevisionEditEntry):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('edit entry must be an object')
        raw_fields = data.get('fields') or ()
        if isinstance(raw_fields, (str, bytes)) or not isinstance(
            raw_fields, Sequence
        ):
            raise InvalidArgument('edit entry fields must be a sequence')
        return cls(
            actor_id=data.get('actor_id', ''),  # type: ignore[arg-type]
            edited_at=data.get('edited_at'),  # type: ignore[arg-type]
            fields=tuple(raw_fields),
        )


@dataclass(frozen=True)
class RevisionProvenance:
    '''修订的来源、模型/提示词版本、审核冻结与人工修改轨迹。'''

    source: RevisionSource = 'manual'
    model: str | None = None
    prompt_version: str | None = None
    agent_session_id: str | None = None
    agent_operation_id: str | None = None
    generated_at: datetime | None = None
    frozen_by: str | None = None
    frozen_at: datetime | None = None
    edits: tuple[RevisionEditEntry, ...] = ()

    def __post_init__(self) -> None:
        source = self.source
        if isinstance(source, str):
            source = source.strip()  # type: ignore[assignment]
        if source not in REVISION_SOURCES:
            raise InvalidArgument(
                f'provenance source must be one of {REVISION_SOURCES}'
            )
        object.__setattr__(self, 'source', source)
        object.__setattr__(self, 'model', _optional_clean_str(self.model))
        object.__setattr__(
            self, 'prompt_version', _optional_clean_str(self.prompt_version)
        )
        object.__setattr__(
            self,
            'agent_session_id',
            _optional_clean_str(self.agent_session_id),
        )
        object.__setattr__(
            self,
            'agent_operation_id',
            _optional_clean_str(self.agent_operation_id),
        )
        object.__setattr__(
            self, 'generated_at', _parse_iso_datetime(self.generated_at)
        )
        object.__setattr__(
            self, 'frozen_by', _optional_clean_str(self.frozen_by)
        )
        object.__setattr__(
            self, 'frozen_at', _parse_iso_datetime(self.frozen_at)
        )
        normalized_edits = tuple(
            RevisionEditEntry.from_dict(item) for item in (self.edits or ())
        )
        object.__setattr__(self, 'edits', normalized_edits)

    def to_dict(self) -> dict[str, Any]:
        return {
            'source': self.source,
            'model': self.model,
            'prompt_version': self.prompt_version,
            'agent_session_id': self.agent_session_id,
            'agent_operation_id': self.agent_operation_id,
            'generated_at': _format_iso_datetime(self.generated_at),
            'frozen_by': self.frozen_by,
            'frozen_at': _format_iso_datetime(self.frozen_at),
            'edits': [entry.to_dict() for entry in self.edits],
        }

    @classmethod
    def from_dict(cls, data: object) -> RevisionProvenance:
        if data is None:
            return cls()
        if isinstance(data, RevisionProvenance):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('provenance must be an object or None')
        raw_edits = data.get('edits') or ()
        if isinstance(raw_edits, (str, bytes)) or not isinstance(
            raw_edits, Sequence
        ):
            raise InvalidArgument('provenance edits must be a sequence')
        return cls(
            source=data.get('source', 'manual'),  # type: ignore[arg-type]
            model=data.get('model'),  # type: ignore[arg-type]
            prompt_version=data.get('prompt_version'),  # type: ignore[arg-type]
            agent_session_id=data.get('agent_session_id'),  # type: ignore[arg-type]
            agent_operation_id=data.get('agent_operation_id'),  # type: ignore[arg-type]
            generated_at=data.get('generated_at'),  # type: ignore[arg-type]
            frozen_by=data.get('frozen_by'),  # type: ignore[arg-type]
            frozen_at=data.get('frozen_at'),  # type: ignore[arg-type]
            edits=tuple(
                RevisionEditEntry.from_dict(item) for item in raw_edits
            ),
        )


@dataclass(frozen=True)
class RevisionBaseline:
    '''AI 初次生成草稿时的只读内容快照，用于展示人工审改差异。'''

    name: str
    description: str = ''
    proj_ver: str = ''
    requirements: tuple[RequirementRef, ...] = ()
    spec: TestCaseSpec | None = None
    implementation_files: Mapping[str, str] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise InvalidArgument('baseline name must not be empty')
        if not isinstance(self.description, str):
            raise InvalidArgument('baseline description must be a string')
        if not isinstance(self.proj_ver, str):
            raise InvalidArgument('baseline proj_ver must be a string')
        object.__setattr__(self, 'name', self.name.strip())
        object.__setattr__(self, 'proj_ver', self.proj_ver.strip())
        object.__setattr__(
            self, 'requirements', normalize_requirements(self.requirements)
        )
        object.__setattr__(self, 'spec', normalize_spec(self.spec))
        if self.implementation_files is None:
            normalized_files = None
        else:
            if not isinstance(self.implementation_files, Mapping):
                raise InvalidArgument(
                    'baseline implementation_files must be a mapping or None'
                )
            normalized_files = {
                str(k): str(v)
                for k, v in sorted(self.implementation_files.items())
            }
        object.__setattr__(self, 'implementation_files', normalized_files)

    def to_dict(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'description': self.description,
            'proj_ver': self.proj_ver,
            'requirements': [ref.to_dict() for ref in self.requirements],
            'spec': None if self.spec is None else self.spec.to_dict(),
            'implementation_files': (
                None
                if self.implementation_files is None
                else dict(self.implementation_files)
            ),
        }

    @classmethod
    def from_dict(cls, data: object) -> RevisionBaseline | None:
        if data is None:
            return None
        if isinstance(data, RevisionBaseline):
            return data
        if not isinstance(data, Mapping):
            raise InvalidArgument('ai_baseline must be an object or None')
        return cls(
            name=data.get('name', ''),  # type: ignore[arg-type]
            description=data.get('description', ''),  # type: ignore[arg-type]
            proj_ver=data.get('proj_ver', ''),  # type: ignore[arg-type]
            requirements=normalize_requirements(data.get('requirements')),
            spec=normalize_spec(data.get('spec')),
            implementation_files=data.get('implementation_files'),  # type: ignore[arg-type]
        )


def _diff_detail_fields(
    revision: TestPointVersion,
    detail: RevisionDetail,
    proj_ver: str | None,
) -> tuple[str, ...]:
    changed: list[str] = []
    if revision.name != detail.name:
        changed.append('name')
    if revision.description != detail.description:
        changed.append('description')
    if proj_ver is not None and revision.proj_ver != proj_ver:
        changed.append('proj_ver')
    if tuple(revision.requirements or ()) != detail.requirements:
        changed.append('requirements')
    old_spec = revision.spec or TestCaseSpec()
    new_spec = detail.spec or TestCaseSpec()
    for field_name in (
        'category',
        'priority',
        'endpoint',
        'preconditions',
        'request_params',
        'expected',
        'cleanup',
    ):
        if getattr(old_spec, field_name) != getattr(new_spec, field_name):
            changed.append(f'spec.{field_name}')
    return tuple(changed)


@dataclass(frozen=True)
class RevisionDetail:
    '''ReviseTestPoint / UpdateDraftRevision 提供的内容。实现由 SetImplementation 补。'''

    name: str
    description: str = ''
    requirements: tuple[RequirementRef, ...] = ()
    spec: TestCaseSpec | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise InvalidArgument('revision name must not be empty')
        if not isinstance(self.description, str):
            raise InvalidArgument('revision description must be a string')
        object.__setattr__(self, 'name', self.name.strip())
        object.__setattr__(
            self, 'requirements', normalize_requirements(self.requirements)
        )
        object.__setattr__(self, 'spec', normalize_spec(self.spec))


@dataclass(kw_only=True)
class LibNode:
    '''用例树节点。删除是软删除，节点和已冻结修订的历史都保留。'''

    node_type: ClassVar[NodeType]

    node_id: str
    project_id: str
    parent_id: str | None
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str
    is_deleted: bool = False

    @classmethod
    def create(cls, project_id: str, parent_id: str | None, actor_id: str,
               **fields) -> Self:
        now = now_utc()
        return cls(
            node_id=new_id(),
            project_id=project_id,
            parent_id=parent_id,
            created_at=now,
            updated_at=now,
            created_by=actor_id,
            updated_by=actor_id,
            **fields,
        )

    def _touch(self, actor_id: str) -> None:
        self.updated_at = now_utc()
        self.updated_by = actor_id

    def soft_delete(self, actor_id: str) -> None:
        if self.is_deleted:
            raise NodeDeleted(self.node_id)
        self.is_deleted = True
        self._touch(actor_id)


@dataclass(kw_only=True)
class Section(LibNode):
    '''目录节点，只负责组织结构；内容的变化由子节点承担。'''

    node_type: ClassVar[NodeType] = 'section'

    name: str


@dataclass
class TestPointVersion:
    '''测试点的一条修订，是 TestPoint 聚合内的实体。

    草稿状态可原地修改名称、描述、需求关联、结构化规格与实现；冻结后全部不可变。
    '''

    testpoint_id: str
    revision_ver: int
    name: str
    description: str
    implementation: Implementation | None
    proj_ver: str
    status: RevisionStatus
    created_at: datetime
    created_by: str
    requirements: tuple[RequirementRef, ...] = ()
    spec: TestCaseSpec | None = None
    provenance: RevisionProvenance = field(default_factory=RevisionProvenance)
    ai_baseline: RevisionBaseline | None = None

    @property
    def is_frozen(self) -> bool:
        return self.status == 'frozen'


@dataclass(kw_only=True)
class TestPoint(LibNode):
    '''测试点聚合根，自己持有按序号线性增长的修订历史。'''

    node_type: ClassVar[NodeType] = 'testpoint'

    revisions: list[TestPointVersion] = field(default_factory=list)

    @property
    def latest_revision(self) -> TestPointVersion | None:
        return max(self.revisions, key=lambda r: r.revision_ver, default=None)

    @property
    def latest_frozen_revision(self) -> TestPointVersion | None:
        frozen = [r for r in self.revisions if r.is_frozen]
        return max(frozen, key=lambda r: r.revision_ver, default=None)

    def revision(self, revision_ver: int) -> TestPointVersion | None:
        return next(
            (r for r in self.revisions if r.revision_ver == revision_ver),
            None,
        )

    def content_unchanged(self, detail: RevisionDetail) -> bool:
        latest = self.latest_revision
        return (
            latest is not None
            and latest.name == detail.name
            and latest.description == detail.description
            and tuple(latest.requirements or ()) == detail.requirements
            and latest.spec == detail.spec
        )

    def add_revision(
        self,
        proj_ver: str,
        detail: RevisionDetail,
        actor_id: str,
        *,
        provenance: RevisionProvenance | None = None,
    ) -> TestPointVersion:
        '''产生一条新修订；实现为空，状态为草稿。'''
        if self.is_deleted:
            raise NodeDeleted(self.node_id)

        resolved_provenance = (
            RevisionProvenance.from_dict(provenance)
            if provenance is not None
            else RevisionProvenance(source='manual')
        )
        baseline = (
            RevisionBaseline(
                name=detail.name,
                description=detail.description,
                proj_ver=proj_ver,
                requirements=detail.requirements,
                spec=detail.spec,
                implementation_files=None,
            )
            if resolved_provenance.source == 'ai'
            else None
        )
        revision = TestPointVersion(
            testpoint_id=self.node_id,
            revision_ver=max(
                (r.revision_ver for r in self.revisions), default=0
            ) + 1,
            name=detail.name,
            description=detail.description,
            implementation=None,
            proj_ver=proj_ver,
            status='draft',
            created_at=now_utc(),
            created_by=actor_id,
            requirements=detail.requirements,
            spec=detail.spec,
            provenance=resolved_provenance,
            ai_baseline=baseline,
        )
        self.revisions.append(revision)
        self._touch(actor_id)
        return revision

    def update_draft_revision(
        self,
        revision_ver: int,
        detail: RevisionDetail,
        actor_id: str,
        *,
        proj_ver: str | None = None,
    ) -> TestPointVersion:
        '''原地更新草稿修订的名称、描述、需求关联与结构化规格；冻结后拒绝修改。'''
        if self.is_deleted:
            raise NodeDeleted(self.node_id)
        revision = self.revision(revision_ver)
        if revision is None:
            raise RevisionNotFound(self.node_id, revision_ver)
        if revision.is_frozen:
            raise RevisionFrozen(self.node_id, revision_ver)

        changed_fields = _diff_detail_fields(revision, detail, proj_ver)
        revision.name = detail.name
        revision.description = detail.description
        revision.requirements = detail.requirements
        revision.spec = detail.spec
        if proj_ver is not None:
            revision.proj_ver = proj_ver

        if changed_fields:
            cur = revision.provenance or RevisionProvenance()
            next_source: RevisionSource = (
                'ai_edited' if cur.source == 'ai' else cur.source
            )
            entry = RevisionEditEntry(
                actor_id=actor_id,
                edited_at=now_utc(),
                fields=changed_fields,
            )
            revision.provenance = replace(
                cur,
                source=next_source,
                edits=cur.edits + (entry,),
            )

        self._touch(actor_id)
        return revision

    def set_implementation(
        self,
        revision_ver: int,
        implementation: Implementation,
        actor_id: str,
        *,
        files: Mapping[str, str] | None = None,
        provenance: RevisionProvenance | None = None,
    ) -> TestPointVersion:
        '''为草稿修订设置或整包覆盖实现。'''
        if self.is_deleted:
            raise NodeDeleted(self.node_id)
        revision = self.revision(revision_ver)
        if revision is None:
            raise RevisionNotFound(self.node_id, revision_ver)
        if revision.is_frozen:
            raise RevisionFrozen(self.node_id, revision_ver)
        if not isinstance(implementation, Implementation):
            raise InvalidArgument(
                'implementation must be an Implementation'
            )

        changed = revision.implementation != implementation
        revision.implementation = implementation

        cur = revision.provenance or RevisionProvenance()
        incoming = (
            RevisionProvenance.from_dict(provenance)
            if provenance is not None
            else None
        )
        clean_files = dict(files) if files is not None else None

        if incoming is not None and incoming.source == 'ai':
            if cur.source == 'manual':
                # 方案 A：人工新建用例 + AI 补充实现，归为 ai_edited 并保留模型与提示词版本。
                revision.provenance = replace(
                    cur,
                    source='ai_edited',
                    model=incoming.model or cur.model,
                    prompt_version=incoming.prompt_version or cur.prompt_version,
                    agent_session_id=(
                        incoming.agent_session_id or cur.agent_session_id
                    ),
                    agent_operation_id=(
                        incoming.agent_operation_id or cur.agent_operation_id
                    ),
                    generated_at=incoming.generated_at or cur.generated_at,
                )
                if revision.ai_baseline is None:
                    revision.ai_baseline = RevisionBaseline(
                        name=revision.name,
                        description=revision.description,
                        proj_ver=revision.proj_ver,
                        requirements=tuple(revision.requirements or ()),
                        spec=revision.spec,
                        implementation_files=clean_files,
                    )
            else:
                revision.provenance = replace(
                    cur,
                    model=cur.model or incoming.model,
                    prompt_version=cur.prompt_version or incoming.prompt_version,
                    agent_session_id=(
                        cur.agent_session_id or incoming.agent_session_id
                    ),
                    agent_operation_id=(
                        cur.agent_operation_id or incoming.agent_operation_id
                    ),
                    generated_at=cur.generated_at or incoming.generated_at,
                )
                human_edited_code = any(
                    'implementation' in entry.fields for entry in cur.edits
                )
                if (
                    revision.ai_baseline is not None
                    and revision.ai_baseline.implementation_files is None
                    and clean_files is not None
                    and not human_edited_code
                ):
                    revision.ai_baseline = replace(
                        revision.ai_baseline,
                        implementation_files=clean_files,
                    )
        elif changed:
            next_source: RevisionSource = (
                'ai_edited' if cur.source == 'ai' else cur.source
            )
            entry = RevisionEditEntry(
                actor_id=actor_id,
                edited_at=now_utc(),
                fields=('implementation',),
            )
            revision.provenance = replace(
                cur,
                source=next_source,
                edits=cur.edits + (entry,),
            )

        self._touch(actor_id)
        return revision

    def freeze(self, revision_ver: int, actor_id: str) -> TestPointVersion:
        '''冻结草稿修订；冻结后内容与实现都不可变，且不可撤销。'''
        if self.is_deleted:
            raise NodeDeleted(self.node_id)
        revision = self.revision(revision_ver)
        if revision is None:
            raise RevisionNotFound(self.node_id, revision_ver)
        if revision.is_frozen:
            raise RevisionFrozen(self.node_id, revision_ver)
        implementation = revision.implementation
        if implementation is None or not implementation.source.files:
            raise ImplementationRequired(self.node_id, revision_ver)

        revision.status = 'frozen'
        cur = revision.provenance or RevisionProvenance()
        revision.provenance = replace(
            cur,
            frozen_by=actor_id,
            frozen_at=now_utc(),
        )
        self._touch(actor_id)
        return revision
