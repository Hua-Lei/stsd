'''Agent 用例库读端口的用例库适配。

目录树、修订详情和实现文件都取自用例库的公开读接口；用例库报业务错误时
折叠为"读不到"。跨项目校验用读模型里的 ``project_id`` 完成，端口不把项目
过滤下推给用例库。

目录路径按层往下找，每次 ``get_section_tree`` 都是用例库自己的短只读事务；
``seen`` 集合防止脏数据里的父子环让遍历停不下来。
'''

from __future__ import annotations

from collections.abc import Mapping

from stsd.agent.ports import LibraryReader
from stsd.agent.records import RevisionDetail, SectionNode
from stsd.library import (
    GetImplementationFiles,
    GetSectionTree,
    GetTestPointDetail,
    GetTestPointLatestRevision,
    LibraryApp,
    LibraryError,
    SectionTreeNode,
    TestPointDetail,
    TestPointTreeNode,
)


class LibraryAgentReader(LibraryReader):
    '''用用例库的读接口实现 ``LibraryReader``。'''

    def __init__(self, library: LibraryApp) -> None:
        self._library = library

    def get_section_tree(
        self, project_id: str, section_id: str | None
    ) -> tuple[SectionNode, ...] | None:
        try:
            nodes = self._library.get_section_tree(
                GetSectionTree(project_id=project_id, section_id=section_id)
            )
        except LibraryError:
            return None
        return tuple(_section_node(node) for node in nodes)

    def find_section_path(
        self, project_id: str, section_id: str
    ) -> tuple[str, ...] | None:
        seen: set[str] = set()
        pending: list[tuple[str | None, tuple[str, ...]]] = [(None, ())]
        while pending:
            parent_id, path = pending.pop()
            try:
                nodes = self._library.get_section_tree(
                    GetSectionTree(
                        project_id=project_id, section_id=parent_id
                    )
                )
            except LibraryError:
                continue
            for node in nodes:
                if isinstance(node, TestPointTreeNode):
                    continue
                if node.node_id == section_id:
                    return (*path, node.name)
                if node.node_id in seen:
                    continue
                seen.add(node.node_id)
                pending.append((node.node_id, (*path, node.name)))
        return None

    def get_testpoint_latest(
        self, project_id: str, testpoint_id: str
    ) -> RevisionDetail | None:
        try:
            detail = self._library.get_testpoint_latest_revision(
                GetTestPointLatestRevision(testpoint_id=testpoint_id)
            )
        except LibraryError:
            return None
        return _revision_detail(detail, project_id)

    def get_testpoint_detail(
        self, project_id: str, testpoint_id: str, revision_ver: int
    ) -> RevisionDetail | None:
        try:
            detail = self._library.get_testpoint_detail(
                GetTestPointDetail(
                    testpoint_id=testpoint_id, revision_ver=revision_ver
                )
            )
        except LibraryError:
            return None
        return _revision_detail(detail, project_id)

    def get_implementation_files(
        self, testpoint_id: str, revision_ver: int
    ) -> Mapping[str, str] | None:
        try:
            files = self._library.get_implementation_files(
                GetImplementationFiles(
                    testpoint_id=testpoint_id, revision_ver=revision_ver
                )
            )
        except LibraryError:
            return None
        return dict(files)


def _section_node(node: SectionTreeNode | TestPointTreeNode) -> SectionNode:
    if isinstance(node, TestPointTreeNode):
        return SectionNode(
            node_type='testpoint',
            node_id=node.node_id,
            parent_id=node.parent_id,
            name=node.name,
            latest_revision_ver=node.latest_revision_ver,
            latest_revision_status=node.latest_revision_status,
            latest_frozen_revision_ver=node.latest_frozen_revision_ver,
            requirement_ids=node.requirement_ids,
            category=node.category,
        )
    return SectionNode(
        node_type='section',
        node_id=node.node_id,
        parent_id=node.parent_id,
        name=node.name,
    )


def _revision_detail(
    detail: TestPointDetail, project_id: str
) -> RevisionDetail | None:
    if detail.project_id != project_id:
        return None
    return RevisionDetail(
        testpoint_id=detail.testpoint_id,
        project_id=detail.project_id,
        revision_ver=detail.revision_ver,
        name=detail.name,
        description=detail.description,
        implementation=detail.implementation,
        proj_ver=detail.proj_ver,
        status=detail.status,
        testpoint_deleted=detail.testpoint_deleted,
        requirements=tuple(ref.to_dict() for ref in detail.requirements),
        spec=None if detail.spec is None else detail.spec.to_dict(),
    )
