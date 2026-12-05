'''Access 的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.access import (
    AddProjectVersion,
    AddUserToProject,
    CreateProject,
    CreateUser,
    Document,
    GetProject,
    GetProjectMembers,
    GetProjectVersion,
    GetUserProjects,
    ListProjectVersions,
    ProjectMemberView,
    ProjectVersionView,
    ProjectView,
    RemoveProjectMemberResult,
    RemoveUserFromProject,
    UserInfo,
    UserView,
)
from stsd.api.deps import ActorDep, ContextDep
from stsd.api.errors import ApiError
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddProjectMemberRequest,
    AddProjectVersionRequest,
    CreateProjectRequest,
    CreateUserRequest,
)

router = APIRouter(
    prefix='/api', tags=['access'], responses=ERROR_RESPONSES
)


@router.post('/users', status_code=201)
def create_user(
    payload: CreateUserRequest, context: ContextDep, actor: ActorDep
) -> UserView:
    return context.access.create_user(
        CreateUser(
            actor_id=actor,
            user_info=UserInfo(name=payload.name, email=payload.email),
        )
    )


@router.get('/users/{user_id}/projects')
def get_user_projects(
    user_id: str, context: ContextDep
) -> list[ProjectView]:
    return context.access.get_user_projects(
        GetUserProjects(user_id=user_id)
    )


@router.post('/projects', status_code=201)
def create_project(
    payload: CreateProjectRequest, context: ContextDep, actor: ActorDep
) -> ProjectView:
    return context.access.create_project(
        CreateProject(
            actor_id=actor,
            project_name=payload.name,
            web_config=payload.web_config,
        )
    )


@router.get('/projects/{project_id}')
def get_project(project_id: str, context: ContextDep) -> ProjectView:
    return context.access.get_project(GetProject(project_id=project_id))


@router.get('/projects/{project_id}/members')
def get_project_members(
    project_id: str, context: ContextDep
) -> list[ProjectMemberView]:
    return context.access.get_project_members(
        GetProjectMembers(project_id=project_id)
    )


@router.post(
    '/projects/{project_id}/members',
    status_code=201,
)
def add_project_member(
    project_id: str,
    payload: AddProjectMemberRequest,
    context: ContextDep,
    actor: ActorDep,
) -> ProjectMemberView:
    user_info = None
    if payload.name is not None:
        if payload.email is None or not payload.email.strip():
            raise ApiError(
                422,
                'INVALID_ARGUMENT',
                'email is required when name is provided',
            )
        user_info = UserInfo(name=payload.name, email=payload.email)
    elif payload.email is not None:
        raise ApiError(
            422,
            'INVALID_ARGUMENT',
            'name is required when email is provided',
        )
    return context.access.add_user_to_project(
        AddUserToProject(
            actor_id=actor,
            project_id=project_id,
            target_user_id=payload.user_id,
            user_info=user_info,
        )
    )


@router.delete('/projects/{project_id}/members/{user_id}')
def remove_project_member(
    project_id: str,
    user_id: str,
    context: ContextDep,
    actor: ActorDep,
) -> RemoveProjectMemberResult:
    return context.access.remove_user_from_project(
        RemoveUserFromProject(
            actor_id=actor,
            project_id=project_id,
            target_user_id=user_id,
        )
    )


@router.get('/projects/{project_id}/versions')
def list_project_versions(
    project_id: str, context: ContextDep
) -> list[str]:
    return context.access.list_project_versions(
        ListProjectVersions(project_id=project_id)
    )


@router.post(
    '/projects/{project_id}/versions',
    status_code=201,
)
def add_project_version(
    project_id: str,
    payload: AddProjectVersionRequest,
    context: ContextDep,
    actor: ActorDep,
) -> ProjectVersionView:
    return context.access.add_project_version(
        AddProjectVersion(
            actor_id=actor,
            project_id=project_id,
            proj_ver=payload.proj_ver,
            docs=[
                Document(kind=document.kind, text=document.text)
                for document in payload.docs
            ],
        )
    )


@router.get(
    '/projects/{project_id}/versions/{proj_ver}',
)
def get_project_version(
    project_id: str, proj_ver: str, context: ContextDep
) -> ProjectVersionView:
    return context.access.get_project_version(
        GetProjectVersion(project_id=project_id, proj_ver=proj_ver)
    )
