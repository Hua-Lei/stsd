'''跨模块版本测试范围、排除项与需求覆盖率计算。'''

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from stsd.access import (
    AccessApp,
    AccessError,
    GetProjectVersion,
)
from stsd.library import (
    GetSectionTree,
    GetTestPointDetail,
    LibraryApp,
    LibraryError,
    TestPointTreeNode,
)
from stsd.task.analysis.ports import (
    ExclusionEntrySnapshot,
    ScopeEntrySnapshot,
    VersionScopeReader,
    VersionScopeSnapshot,
)


@dataclass(frozen=True)
class CoveredCaseRef:
    '''覆盖某条需求的已冻结测试点摘要。'''

    testpoint_id: str
    name: str
    revision_ver: int
    proj_ver: str


@dataclass(frozen=True)
class RequirementCoverageItem:
    '''单条纳入范围需求的需求覆盖明细。'''

    req_id: str
    title: str
    note: str
    covered: bool
    frozen_cases: tuple[CoveredCaseRef, ...] = ()


@dataclass(frozen=True)
class VersionCoverageSummary:
    '''某个项目版本的需求覆盖率与范围统计。'''

    project_id: str
    proj_ver: str
    covered_count: int
    total_count: int
    coverage_rate: float | None
    items: tuple[RequirementCoverageItem, ...] = ()
    uncovered_req_ids: tuple[str, ...] = ()
    frozen_testpoint_count: int = 0
    exclusion_count: int = 0


def compute_version_coverage(
    access: AccessApp,
    library: LibraryApp,
    project_id: str,
    proj_ver: str,
) -> VersionCoverageSummary:
    '''按 Access 范围定义与用例库已冻结测试点计算本轮需求覆盖率。'''

    version = access.get_project_version(
        GetProjectVersion(project_id=project_id, proj_ver=proj_ver)
    )

    frozen_nodes = _collect_frozen_testpoints(library, project_id)
    by_req: dict[str, list[CoveredCaseRef]] = {}
    seen_case_by_req: dict[str, set[str]] = {}

    for node in frozen_nodes:
        revision_ver = node.latest_frozen_revision_ver
        if revision_ver is None:  # pragma: no cover - 已过滤
            continue
        detail = library.get_testpoint_detail(
            GetTestPointDetail(
                testpoint_id=node.node_id,
                revision_ver=revision_ver,
            )
        )
        case_ref = CoveredCaseRef(
            testpoint_id=detail.testpoint_id,
            name=detail.name,
            revision_ver=detail.revision_ver,
            proj_ver=detail.proj_ver,
        )
        for req in detail.requirements:
            key = req.req_id.strip().upper()
            if not key:
                continue
            seen = seen_case_by_req.setdefault(key, set())
            if detail.testpoint_id in seen:
                continue
            seen.add(detail.testpoint_id)
            by_req.setdefault(key, []).append(case_ref)

    items: list[RequirementCoverageItem] = []
    uncovered: list[str] = []
    for scope_item in version.scope.in_scope:
        if scope_item.kind != 'requirement':
            continue
        key = scope_item.ref.strip().upper()
        cases = tuple(by_req.get(key, ()))
        covered = len(cases) > 0
        if not covered:
            uncovered.append(scope_item.ref)
        items.append(
            RequirementCoverageItem(
                req_id=scope_item.ref,
                title=scope_item.title,
                note=scope_item.note,
                covered=covered,
                frozen_cases=cases,
            )
        )

    total_count = len(items)
    covered_count = sum(1 for item in items if item.covered)
    coverage_rate = (
        round(covered_count / total_count, 4) if total_count > 0 else None
    )

    return VersionCoverageSummary(
        project_id=version.project_id,
        proj_ver=version.proj_ver,
        covered_count=covered_count,
        total_count=total_count,
        coverage_rate=coverage_rate,
        items=tuple(items),
        uncovered_req_ids=tuple(uncovered),
        frozen_testpoint_count=len(frozen_nodes),
        exclusion_count=len(version.scope.exclusions),
    )


def _collect_frozen_testpoints(
    library: LibraryApp, project_id: str
) -> list[TestPointTreeNode]:
    queue: deque[str | None] = deque([None])
    frozen_nodes: list[TestPointTreeNode] = []
    while queue:
        section_id = queue.popleft()
        nodes = library.get_section_tree(
            GetSectionTree(project_id=project_id, section_id=section_id)
        )
        for node in nodes:
            if node.node_type == 'section':
                queue.append(node.node_id)
            elif node.latest_frozen_revision_ver is not None:
                frozen_nodes.append(node)
    return frozen_nodes


class AnalysisVersionScopeReader(VersionScopeReader):
    '''失败研判模块读取项目版本范围与覆盖率统计的跨模块适配器。'''

    def __init__(self, access: AccessApp, library: LibraryApp) -> None:
        self._access = access
        self._library = library

    def get_scope(
        self, project_id: str, proj_ver: str
    ) -> VersionScopeSnapshot | None:
        if not project_id or not proj_ver:
            return None
        try:
            version = self._access.get_project_version(
                GetProjectVersion(project_id=project_id, proj_ver=proj_ver)
            )
            coverage = compute_version_coverage(
                self._access, self._library, project_id, proj_ver
            )
        except (AccessError, LibraryError):
            return None
        return VersionScopeSnapshot(
            summary=version.scope.summary,
            in_scope=tuple(
                ScopeEntrySnapshot(
                    kind=item.kind,
                    ref=item.ref,
                    title=item.title,
                    note=item.note,
                )
                for item in version.scope.in_scope
            ),
            exclusions=tuple(
                ExclusionEntrySnapshot(
                    target=item.target,
                    reason=item.reason,
                )
                for item in version.scope.exclusions
            ),
            covered_count=coverage.covered_count,
            total_requirements=coverage.total_count,
            uncovered_req_ids=coverage.uncovered_req_ids,
            frozen_testpoint_count=coverage.frozen_testpoint_count,
        )
