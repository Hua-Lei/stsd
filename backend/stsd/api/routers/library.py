'''用例库的 HTTP 路由。'''

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Query

from stsd.api.deps import (
    ContextDep,
    LibraryNodeMemberDep,
    ProjectMemberDep,
    TestpointMemberDep,
)
from stsd.api.errors import ApiError
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddTestPointRequest,
    CreateSectionRequest,
    RequirementRefRequest,
    ReviseTestPointRequest,
    SetImplementationRequest,
    TestCaseSpecRequest,
    UpdateDraftRevisionRequest,
)
from stsd.library import (
    AddTestPoint,
    AuditAndFreeze,
    CreateSection,
    DeleteNode,
    GetFullLibraryTree,
    GetImplementationFiles,
    GetSectionTree,
    GetTestPointDetail,
    GetTestPointLatestRevision,
    ListTestPointRevisions,
    RequirementRef,
    ReviseTestPoint,
    RevisionDetail,
    SectionTreeNode,
    SetImplementation,
    TestCaseSpec,
    TestPointDetail,
    TestPointTreeNode,
    TreeNode,
    UpdateDraftRevision,
)
from stsd.shared.implementation import InvalidImplementation, parse_implementation

router = APIRouter(
    prefix='/api', tags=['library'], responses=ERROR_RESPONSES
)


def _requirements(
    items: list[RequirementRefRequest],
) -> tuple[RequirementRef, ...]:
    return tuple(
        RequirementRef(
            req_id=item.req_id,
            doc_id=item.doc_id,
            title=item.title,
            excerpt=item.excerpt,
        )
        for item in items
    )


def _spec(payload: TestCaseSpecRequest | None) -> TestCaseSpec | None:
    if payload is None:
        return None
    spec = TestCaseSpec(
        category=payload.category,
        priority=payload.priority,
        endpoint=payload.endpoint,
        preconditions=payload.preconditions,
        request_params=payload.request_params,
        expected=payload.expected,
        cleanup=payload.cleanup,
    )
    return None if spec.is_empty else spec


def _detail_payload(detail: TestPointDetail) -> dict[str, Any]:
    '''把修订读模型转成 HTTP 载荷；实现声明保持历史序列化形状。'''

    payload = asdict(detail)
    implementation = detail.implementation
    payload['implementation'] = (
        None if implementation is None else implementation.to_dict()
    )
    payload['requirements'] = [ref.to_dict() for ref in detail.requirements]
    payload['spec'] = None if detail.spec is None else detail.spec.to_dict()
    payload['provenance'] = detail.provenance.to_dict()
    payload['ai_baseline'] = (
        None if detail.ai_baseline is None else detail.ai_baseline.to_dict()
    )
    return payload


@router.post(
    '/projects/{project_id}/library/sections',
    status_code=201,
)
def create_section(
    project_id: str,
    payload: CreateSectionRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> SectionTreeNode:
    return context.library.create_section(
        CreateSection(
            actor_id=actor,
            project_id=project_id,
            parent_id=payload.parent_id,
            name=payload.name,
        )
    )


@router.get('/projects/{project_id}/library/tree')
def get_section_tree(
    project_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
    section_id: str | None = Query(default=None),
) -> list[TreeNode]:
    return context.library.get_section_tree(
        GetSectionTree(project_id=project_id, section_id=section_id)
    )


@router.get('/projects/{project_id}/library/tree/full')
def get_full_library_tree(
    project_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> list[dict[str, Any]]:
    '''一次返回项目完整目录与测试点树，避免前端逐目录串行请求。'''
    return [
        asdict(node)
        for node in context.library.get_full_library_tree(
            GetFullLibraryTree(project_id=project_id)
        )
    ]


@router.post(
    '/projects/{project_id}/library/testpoints',
    status_code=201,
)
def add_testpoint(
    project_id: str,
    payload: AddTestPointRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> TestPointTreeNode:
    return context.library.add_testpoint(
        AddTestPoint(
            actor_id=actor,
            project_id=project_id,
            section_id=payload.section_id,
            name=payload.name,
            proj_ver=payload.proj_ver,
            description=payload.description,
            requirements=_requirements(payload.requirements),
            spec=_spec(payload.spec),
        )
    )


@router.delete('/library/nodes/{node_id}')
def delete_node(
    node_id: str, context: ContextDep, actor: LibraryNodeMemberDep
) -> list[str]:
    return context.library.delete_node(
        DeleteNode(actor_id=actor, node_id=node_id)
    )


@router.post(
    '/library/testpoints/{testpoint_id}/revisions',
    status_code=201,
)
def revise_testpoint(
    testpoint_id: str,
    payload: ReviseTestPointRequest,
    context: ContextDep,
    actor: TestpointMemberDep,
) -> dict[str, Any]:
    return _detail_payload(
        context.library.revise_testpoint(
            ReviseTestPoint(
                actor_id=actor,
                testpoint_id=testpoint_id,
                proj_ver=payload.proj_ver,
                revision_detail=RevisionDetail(
                    name=payload.name,
                    description=payload.description,
                    requirements=_requirements(payload.requirements),
                    spec=_spec(payload.spec),
                ),
            )
        )
    )


@router.put(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}',
)
def update_draft_revision(
    testpoint_id: str,
    revision_ver: int,
    payload: UpdateDraftRevisionRequest,
    context: ContextDep,
    actor: TestpointMemberDep,
) -> dict[str, Any]:
    '''原地更新草稿修订；已冻结修订返回 409 REVISION_FROZEN。'''
    return _detail_payload(
        context.library.update_draft_revision(
            UpdateDraftRevision(
                actor_id=actor,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                proj_ver=payload.proj_ver,
                revision_detail=RevisionDetail(
                    name=payload.name,
                    description=payload.description,
                    requirements=_requirements(payload.requirements),
                    spec=_spec(payload.spec),
                ),
            )
        )
    )


@router.get(
    '/library/testpoints/{testpoint_id}/revisions',
)
def list_testpoint_revisions(
    testpoint_id: str, context: ContextDep, actor: TestpointMemberDep
) -> list[dict[str, Any]]:
    return [
        _detail_payload(detail)
        for detail in context.library.list_testpoint_revisions(
            ListTestPointRevisions(testpoint_id=testpoint_id)
        )
    ]


@router.get(
    '/library/testpoints/{testpoint_id}/revisions/latest',
)
def get_latest_testpoint_revision(
    testpoint_id: str, context: ContextDep, actor: TestpointMemberDep
) -> dict[str, Any]:
    return _detail_payload(
        context.library.get_testpoint_latest_revision(
            GetTestPointLatestRevision(testpoint_id=testpoint_id)
        )
    )


@router.get(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}',
)
def get_testpoint_revision(
    testpoint_id: str,
    revision_ver: int,
    context: ContextDep,
    actor: TestpointMemberDep,
) -> dict[str, Any]:
    return _detail_payload(
        context.library.get_testpoint_detail(
            GetTestPointDetail(
                testpoint_id=testpoint_id, revision_ver=revision_ver
            )
        )
    )


@router.put(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}'
    '/implementation',
)
def set_implementation(
    testpoint_id: str,
    revision_ver: int,
    payload: SetImplementationRequest,
    context: ContextDep,
    actor: TestpointMemberDep,
) -> dict[str, Any]:
    try:
        implementation = parse_implementation(payload.implementation)
    except InvalidImplementation as exc:
        raise ApiError(
            422, 'INVALID_IMPLEMENTATION', str(exc)
        ) from exc
    return _detail_payload(
        context.library.set_implementation(
            SetImplementation(
                actor_id=actor,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                implementation=implementation,
                files=payload.files,
            )
        )
    )


@router.get(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}/files',
)
def get_implementation_files(
    testpoint_id: str,
    revision_ver: int,
    context: ContextDep,
    actor: TestpointMemberDep,
) -> dict[str, str]:
    return context.library.get_implementation_files(
        GetImplementationFiles(
            testpoint_id=testpoint_id, revision_ver=revision_ver
        )
    )


@router.post(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}/freeze',
)
def audit_and_freeze(
    testpoint_id: str,
    revision_ver: int,
    context: ContextDep,
    actor: TestpointMemberDep,
) -> dict[str, Any]:
    return _detail_payload(
        context.library.audit_and_freeze(
            AuditAndFreeze(
                actor_id=actor,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
            )
        )
    )
