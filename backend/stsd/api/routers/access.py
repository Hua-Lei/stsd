'''Access 的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.access import (
    AddProjectVersion,
    AddUserToProject,
    AuthenticateUser,
    CreateProject,
    CreateUser,
    DeleteProject,
    DeleteProjectResult,
    Document,
    DocumentKind,
    GetProject,
    GetProjectMembers,
    GetProjectVersion,
    GetUserProjects,
    ListProjectVersions,
    ProjectMemberView,
    ProjectVersionView,
    ProjectView,
    RemoveProjectMemberResult,
    RemoveProjectVersionDocument,
    RemoveUserFromProject,
    ReplaceProjectVersionDocs,
    SetProjectVersionDocument,
    UpdateProject,
    UserInfo,
    UserView,
)
from stsd.api.deps import ActorDep, ContextDep
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddProjectMemberRequest,
    AddProjectVersionRequest,
    CreateProjectRequest,
    CreateUserRequest,
    LoginRequest,
    ReplaceProjectVersionDocsRequest,
    SetProjectVersionDocumentRequest,
    UpdateProjectRequest,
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
            user_info=UserInfo(
                name=payload.name,
                password=payload.password,
                email=payload.email,
            ),
        )
    )


@router.post('/users/login')
def login(payload: LoginRequest, context: ContextDep) -> UserView:
    return context.access.authenticate_user(
        AuthenticateUser(email=payload.email, password=payload.password)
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


@router.patch('/projects/{project_id}')
def update_project(
    project_id: str,
    payload: UpdateProjectRequest,
    context: ContextDep,
    actor: ActorDep,
) -> ProjectView:
    return context.access.update_project(
        UpdateProject(
            actor_id=actor,
            project_id=project_id,
            project_name=payload.name,
            web_config=payload.web_config,
        )
    )


@router.get('/projects/{project_id}')
def get_project(project_id: str, context: ContextDep) -> ProjectView:
    return context.access.get_project(GetProject(project_id=project_id))


@router.delete('/projects/{project_id}')
def delete_project(
    project_id: str, context: ContextDep, actor: ActorDep
) -> DeleteProjectResult:
    result = context.access.delete_project(
        DeleteProject(actor_id=actor, project_id=project_id)
    )
    context.purge_project_data(project_id)
    return result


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
    return context.access.add_user_to_project(
        AddUserToProject(
            actor_id=actor,
            project_id=project_id,
            target_user_id=payload.user_id,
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


@router.put(
    '/projects/{project_id}/versions/{proj_ver}/documents',
)
def replace_project_version_docs(
    project_id: str,
    proj_ver: str,
    payload: ReplaceProjectVersionDocsRequest,
    context: ContextDep,
    actor: ActorDep,
) -> ProjectVersionView:
    return context.access.replace_project_version_docs(
        ReplaceProjectVersionDocs(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            docs=[
                Document(kind=document.kind, text=document.text)
                for document in payload.docs
            ],
        )
    )


@router.put(
    '/projects/{project_id}/versions/{proj_ver}/documents/{kind}',
)
def set_project_version_document(
    project_id: str,
    proj_ver: str,
    kind: DocumentKind,
    payload: SetProjectVersionDocumentRequest,
    context: ContextDep,
    actor: ActorDep,
) -> ProjectVersionView:
    return context.access.set_project_version_document(
        SetProjectVersionDocument(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            kind=kind,
            text=payload.text,
        )
    )


@router.delete(
    '/projects/{project_id}/versions/{proj_ver}/documents/{kind}',
)
def remove_project_version_document(
    project_id: str,
    proj_ver: str,
    kind: DocumentKind,
    context: ContextDep,
    actor: ActorDep,
) -> ProjectVersionView:
    return context.access.remove_project_version_document(
        RemoveProjectVersionDocument(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            kind=kind,
        )
    )
