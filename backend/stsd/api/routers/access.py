'''Access 的 HTTP 路由。'''

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from stsd.access import (
    AddProjectEnvironment,
    AddProjectVersion,
    AddProjectVersionDocument,
    AddUserToProject,
    AuthenticateUser,
    CreateProject,
    CreateUser,
    DeleteProject,
    DeleteProjectResult,
    Document,
    DocumentSummaryView,
    DocumentView,
    ExclusionItem,
    GetProject,
    GetProjectMembers,
    GetProjectVersion,
    GetProjectVersionDocument,
    GetUser,
    GetUserProjects,
    ListProjectEnvironments,
    ListProjectVersionDocuments,
    ListProjectVersions,
    ProjectEnvironmentsView,
    ProjectEnvironmentView,
    ProjectMemberView,
    ProjectVersionView,
    ProjectView,
    RemoveProjectEnvironment,
    RemoveProjectMemberResult,
    RemoveProjectVersionDocument,
    RemoveUserFromProject,
    ReplaceProjectVersionDocs,
    ScopeItem,
    UpdateProject,
    UpdateProjectEnvironment,
    UpdateProjectVersionDocument,
    UpdateProjectVersionScope,
    UserInfo,
    UserNotFound,
    UserView,
    VersionScope,
)
from stsd.api.auth import issue_access_token
from stsd.api.deps import ActorDep, ContextDep, ProjectMemberDep
from stsd.api.errors import ApiError
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddProjectMemberRequest,
    AddProjectVersionDocumentRequest,
    AddProjectVersionRequest,
    CreateProjectRequest,
    CreateUserRequest,
    DocumentRequest,
    EnvironmentRequest,
    LoginRequest,
    ReplaceProjectVersionDocsRequest,
    UpdateProjectRequest,
    UpdateProjectVersionDocumentRequest,
    UpdateProjectVersionScopeRequest,
    VersionScopeRequest,
)
from stsd.integration.version_coverage import (
    VersionCoverageSummary,
    compute_version_coverage,
)
from stsd.shared.env_config import (
    InvalidEnvironmentConfig,
    ProjectEnvironments,
)

router = APIRouter(
    prefix='/api', tags=['access'], responses=ERROR_RESPONSES
)


def _masked_project(project: ProjectView) -> ProjectView:
    '''HTTP 出站读模型永不返回敏感明文。'''

    try:
        web_config = ProjectEnvironments.from_dict(
            project.web_config
        ).masked_dict()
    except InvalidEnvironmentConfig:
        web_config = ProjectEnvironments().masked_dict()
    return ProjectView(
        project_id=project.project_id,
        name=project.name,
        web_config=web_config,
        created_at=project.created_at,
    )


def _document(payload: DocumentRequest) -> Document:
    '''把请求里的文档形状转成领域值对象；省略 doc_id 时由领域层生成。'''

    kind = payload.kind
    text = payload.text
    name = payload.name
    doc_id = getattr(payload, 'doc_id', None)
    if doc_id:
        return Document(kind=kind, text=text, doc_id=doc_id, name=name)
    return Document(kind=kind, text=text, name=name)


def _version_scope(payload: VersionScopeRequest | None) -> VersionScope:
    if payload is None:
        return VersionScope()
    return VersionScope(
        summary=payload.summary,
        in_scope=tuple(
            ScopeItem(
                kind=item.kind,
                ref=item.ref,
                title=item.title,
                note=item.note,
            )
            for item in payload.in_scope
        ),
        exclusions=tuple(
            ExclusionItem(
                target=item.target,
                reason=item.reason,
            )
            for item in payload.exclusions
        ),
    )


def _session_response(
    user: UserView, context: ContextDep
) -> dict[str, Any]:
    settings = context.auth
    return {
        'user_id': user.user_id,
        'name': user.name,
        'email': user.email,
        'access_token': issue_access_token(
            user.user_id,
            settings.auth_secret,
            settings.auth_ttl_seconds,
        ),
        'token_type': 'bearer',
        'expires_in': settings.auth_ttl_seconds,
    }


@router.post('/users', status_code=201)
def create_user(
    payload: CreateUserRequest, context: ContextDep
) -> dict[str, Any]:
    user = context.access.create_user(
        CreateUser(
            actor_id='self',
            user_info=UserInfo(
                name=payload.name,
                password=payload.password,
                email=payload.email,
            ),
        )
    )
    return _session_response(user, context)


@router.post('/users/login')
def login(
    payload: LoginRequest, context: ContextDep
) -> dict[str, Any]:
    user = context.access.authenticate_user(
        AuthenticateUser(email=payload.email, password=payload.password)
    )
    return _session_response(user, context)


@router.get('/auth/me')
def get_current_user(actor: ActorDep, context: ContextDep) -> UserView:
    try:
        return context.access.get_user(GetUser(user_id=actor))
    except UserNotFound as exc:
        raise ApiError(
            401, 'UNAUTHORIZED', 'access token subject no longer exists'
        ) from exc


@router.get('/users/{user_id}/projects')
def get_user_projects(
    user_id: str, context: ContextDep, actor: ActorDep
) -> list[ProjectView]:
    if user_id != actor:
        raise ApiError(
            403, 'FORBIDDEN', 'users may only list their own projects'
        )
    return [
        _masked_project(project)
        for project in context.access.get_user_projects(
            GetUserProjects(user_id=user_id)
        )
    ]


@router.post('/projects', status_code=201)
def create_project(
    payload: CreateProjectRequest, context: ContextDep, actor: ActorDep
) -> ProjectView:
    return _masked_project(
        context.access.create_project(
            CreateProject(
                actor_id=actor,
                project_name=payload.name,
                web_config=payload.web_config,
            )
        )
    )


@router.patch('/projects/{project_id}')
def update_project(
    project_id: str,
    payload: UpdateProjectRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectView:
    return _masked_project(
        context.access.update_project(
            UpdateProject(
                actor_id=actor,
                project_id=project_id,
                project_name=payload.name,
                web_config=payload.web_config,
            )
        )
    )


@router.get('/projects/{project_id}')
def get_project(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
) -> ProjectView:
    return _masked_project(
        context.access.get_project(GetProject(project_id=project_id))
    )


@router.get('/projects/{project_id}/environments')
def list_project_environments(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
) -> ProjectEnvironmentsView:
    return context.access.list_project_environments(
        ListProjectEnvironments(project_id=project_id)
    )


@router.post(
    '/projects/{project_id}/environments', status_code=201
)
def add_project_environment(
    project_id: str,
    payload: EnvironmentRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectEnvironmentView:
    return context.access.add_project_environment(
        AddProjectEnvironment(
            actor_id=actor,
            project_id=project_id,
            environment=payload.model_dump(exclude_none=False),
        )
    )


@router.put('/projects/{project_id}/environments/{env_id}')
def update_project_environment(
    project_id: str,
    env_id: str,
    payload: EnvironmentRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectEnvironmentView:
    return context.access.update_project_environment(
        UpdateProjectEnvironment(
            actor_id=actor,
            project_id=project_id,
            env_id=env_id,
            environment=payload.model_dump(
                exclude_unset=True, exclude_none=False
            ),
        )
    )


@router.delete('/projects/{project_id}/environments/{env_id}')
def remove_project_environment(
    project_id: str,
    env_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectEnvironmentsView:
    return context.access.remove_project_environment(
        RemoveProjectEnvironment(
            actor_id=actor, project_id=project_id, env_id=env_id
        )
    )


@router.delete('/projects/{project_id}')
def delete_project(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
) -> DeleteProjectResult:
    result = context.access.delete_project(
        DeleteProject(actor_id=actor, project_id=project_id)
    )
    context.purge_project_data(project_id)
    return result


@router.get('/projects/{project_id}/members')
def get_project_members(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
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
    actor: ProjectMemberDep,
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
    actor: ProjectMemberDep,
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
    project_id: str, context: ContextDep, actor: ProjectMemberDep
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
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.add_project_version(
        AddProjectVersion(
            actor_id=actor,
            project_id=project_id,
            proj_ver=payload.proj_ver,
            docs=[_document(document) for document in payload.docs],
            scope=_version_scope(payload.scope),
        )
    )


@router.get(
    '/projects/{project_id}/versions/{proj_ver}',
)
def get_project_version(
    project_id: str,
    proj_ver: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.get_project_version(
        GetProjectVersion(project_id=project_id, proj_ver=proj_ver)
    )


@router.put(
    '/projects/{project_id}/versions/{proj_ver}/scope',
)
def update_project_version_scope(
    project_id: str,
    proj_ver: str,
    payload: UpdateProjectVersionScopeRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.update_project_version_scope(
        UpdateProjectVersionScope(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            scope=_version_scope(payload),
        )
    )


@router.get(
    '/projects/{project_id}/versions/{proj_ver}/coverage',
)
def get_project_version_coverage(
    project_id: str,
    proj_ver: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> VersionCoverageSummary:
    return compute_version_coverage(
        context.access, context.library, project_id, proj_ver
    )


@router.get(
    '/projects/{project_id}/versions/{proj_ver}/documents',
)
def list_project_version_documents(
    project_id: str,
    proj_ver: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> list[DocumentSummaryView]:
    return context.access.list_project_version_documents(
        ListProjectVersionDocuments(project_id=project_id, proj_ver=proj_ver)
    )


@router.post(
    '/projects/{project_id}/versions/{proj_ver}/documents',
    status_code=201,
)
def add_project_version_document(
    project_id: str,
    proj_ver: str,
    payload: AddProjectVersionDocumentRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.add_project_version_document(
        AddProjectVersionDocument(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            kind=payload.kind,
            text=payload.text,
            name=payload.name,
        )
    )


@router.put(
    '/projects/{project_id}/versions/{proj_ver}/documents',
)
def replace_project_version_docs(
    project_id: str,
    proj_ver: str,
    payload: ReplaceProjectVersionDocsRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.replace_project_version_docs(
        ReplaceProjectVersionDocs(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            docs=[_document(document) for document in payload.docs],
        )
    )


@router.get(
    '/projects/{project_id}/versions/{proj_ver}/documents/{doc_id}',
)
def get_project_version_document(
    project_id: str,
    proj_ver: str,
    doc_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> DocumentView:
    return context.access.get_project_version_document(
        GetProjectVersionDocument(
            project_id=project_id, proj_ver=proj_ver, doc_id=doc_id
        )
    )


@router.put(
    '/projects/{project_id}/versions/{proj_ver}/documents/{doc_id}',
)
def update_project_version_document(
    project_id: str,
    proj_ver: str,
    doc_id: str,
    payload: UpdateProjectVersionDocumentRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.update_project_version_document(
        UpdateProjectVersionDocument(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            doc_id=doc_id,
            text=payload.text,
            name=payload.name,
        )
    )


@router.delete(
    '/projects/{project_id}/versions/{proj_ver}/documents/{doc_id}',
)
def remove_project_version_document(
    project_id: str,
    proj_ver: str,
    doc_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ProjectVersionView:
    return context.access.remove_project_version_document(
        RemoveProjectVersionDocument(
            actor_id=actor,
            project_id=project_id,
            proj_ver=proj_ver,
            doc_id=doc_id,
        )
    )
