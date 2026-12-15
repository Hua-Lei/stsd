'''用例库领域模型。

用例树由两种节点构成：Section 是目录，只负责组织结构；测试点（TestPoint）
拥有一条按序号线性增长的修订历史。

修订由 ``(testpoint_id, revision_ver)`` 标识，``proj_ver`` 只说明这次修订
针对哪个项目版本写成，不参与标识。草稿修订可以原地修改名称、描述、需求关联、
结构化规格与实现；一旦冻结，内容与实现均不可变且不可撤销。
'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
NodeType = Literal['section', 'testpoint']
TestCaseCategory = Literal[
    'normal', 'boundary', 'permission', 'exception', 'other'
]
TestCasePriority = Literal['P0', 'P1', 'P2', 'P3']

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

    def add_revision(self, proj_ver: str, detail: RevisionDetail,
                     actor_id: str) -> TestPointVersion:
        '''产生一条新修订；实现为空，状态为草稿。'''
        if self.is_deleted:
            raise NodeDeleted(self.node_id)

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

        revision.name = detail.name
        revision.description = detail.description
        revision.requirements = detail.requirements
        revision.spec = detail.spec
        if proj_ver is not None:
            revision.proj_ver = proj_ver
        self._touch(actor_id)
        return revision

    def set_implementation(self, revision_ver: int,
                           implementation: Implementation,
                           actor_id: str) -> TestPointVersion:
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

        revision.implementation = implementation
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
        self._touch(actor_id)
        return revision
