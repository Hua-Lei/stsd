'''用例库的 HTTP 路由。'''

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Query

from stsd.api.deps import ActorDep, ContextDep
from stsd.api.errors import ApiError
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddTestPointRequest,
    CreateSectionRequest,
    ReviseTestPointRequest,
    SetImplementationRequest,
)
from stsd.library import (
    AddTestPoint,
    AuditAndFreeze,
    CreateSection,
    DeleteNode,
    GetImplementationFiles,
    GetSectionTree,
    GetTestPointDetail,
    GetTestPointLatestRevision,
    ListTestPointRevisions,
    ReviseTestPoint,
    RevisionDetail,
    SectionTreeNode,
    SetImplementation,
    TestPointDetail,
    TestPointTreeNode,
    TreeNode,
)
from stsd.shared.implementation import InvalidImplementation, parse_implementation

router = APIRouter(
    prefix='/api', tags=['library'], responses=ERROR_RESPONSES
)


def _detail_payload(detail: TestPointDetail) -> dict[str, Any]:
    '''把修订读模型转成 HTTP 载荷；实现声明保持历史序列化形状。'''

    payload = asdict(detail)
    implementation = detail.implementation
    payload['implementation'] = (
        None if implementation is None else implementation.to_dict()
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
    actor: ActorDep,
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
    section_id: str | None = Query(default=None),
) -> list[TreeNode]:
    return context.library.get_section_tree(
        GetSectionTree(project_id=project_id, section_id=section_id)
    )


@router.post(
    '/projects/{project_id}/library/testpoints',
    status_code=201,
)
def add_testpoint(
    project_id: str,
    payload: AddTestPointRequest,
    context: ContextDep,
    actor: ActorDep,
) -> TestPointTreeNode:
    return context.library.add_testpoint(
        AddTestPoint(
            actor_id=actor,
            project_id=project_id,
            section_id=payload.section_id,
            name=payload.name,
            proj_ver=payload.proj_ver,
            description=payload.description,
        )
    )


@router.delete('/library/nodes/{node_id}')
def delete_node(
    node_id: str, context: ContextDep, actor: ActorDep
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
    actor: ActorDep,
) -> dict[str, Any]:
    return _detail_payload(
        context.library.revise_testpoint(
            ReviseTestPoint(
                actor_id=actor,
                testpoint_id=testpoint_id,
                proj_ver=payload.proj_ver,
                revision_detail=RevisionDetail(
                    name=payload.name, description=payload.description
                ),
            )
        )
    )


@router.get(
    '/library/testpoints/{testpoint_id}/revisions',
)
def list_testpoint_revisions(
    testpoint_id: str, context: ContextDep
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
    testpoint_id: str, context: ContextDep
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
    testpoint_id: str, revision_ver: int, context: ContextDep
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
    actor: ActorDep,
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
    testpoint_id: str, revision_ver: int, context: ContextDep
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
    actor: ActorDep,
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
