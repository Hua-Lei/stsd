'''用例库的读模型。

读接口返回不可变的只读对象，而不是聚合本身。
树节点带上界面直接需要的修订信息，浏览一棵树时不必逐个查询详情。
'''

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from stsd.library.domain.model import (
    RequirementRef,
    RevisionBaseline,
    RevisionProvenance,
    RevisionSource,
    RevisionStatus,
    TestCaseCategory,
    TestCaseSpec,
)
from stsd.shared.implementation import Implementation


@dataclass(frozen=True)
class SectionTreeNode:
    node_type: Literal['section']
    node_id: str
    project_id: str
    parent_id: str | None
    name: str
    created_at: datetime


@dataclass(frozen=True)
class TestPointTreeNode:
    node_type: Literal['testpoint']
    node_id: str
    project_id: str
    parent_id: str | None
    name: str
    latest_revision_ver: int
    latest_revision_status: RevisionStatus
    latest_frozen_revision_ver: int | None
    created_at: datetime
    requirement_ids: tuple[str, ...] = ()
    category: TestCaseCategory | None = None
    latest_revision_source: RevisionSource = 'manual'


TreeNode = SectionTreeNode | TestPointTreeNode


@dataclass(frozen=True)
class FullSectionTreeNode:
    node_type: Literal['section']
    node_id: str
    project_id: str
    parent_id: str | None
    name: str
    created_at: datetime
    children: tuple[FullTreeNode, ...] = ()


FullTreeNode = FullSectionTreeNode | TestPointTreeNode


@dataclass(frozen=True)
class TestPointDetail:
    testpoint_id: str
    project_id: str
    revision_ver: int
    name: str
    description: str
    implementation: Implementation | None
    proj_ver: str
    status: RevisionStatus
    testpoint_deleted: bool
    created_at: datetime
    created_by: str
    requirements: tuple[RequirementRef, ...] = ()
    spec: TestCaseSpec | None = None
    provenance: RevisionProvenance = field(default_factory=RevisionProvenance)
    ai_baseline: RevisionBaseline | None = None
