'''HTTP 入口层的依赖。'''

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from stsd.access import GetProjectMembers, GetUserProjects
from stsd.agent import GetSessionProject, SessionNotFound
from stsd.api.auth import InvalidToken, verify_access_token
from stsd.api.errors import ApiError
from stsd.bootstrap import AppContext
from stsd.library import GetNodeProject
from stsd.task.planning import TaskNotFound
from stsd.task.results import GetRun


def get_context(request: Request) -> AppContext:
    return request.app.state.context


ContextDep = Annotated[AppContext, Depends(get_context)]


def require_actor(
    context: ContextDep,
    authorization: Annotated[
        str | None, Header(alias='Authorization')
    ] = None,
) -> str:
    '''从 Authorization 令牌中取可信的操作者标识。'''

    token = _bearer_token(authorization)
    if token is None:
        raise ApiError(
            401, 'UNAUTHORIZED', 'missing or invalid Authorization header'
        )
    try:
        return verify_access_token(token, context.auth.auth_secret)
    except InvalidToken as exc:
        raise ApiError(401, 'UNAUTHORIZED', str(exc)) from exc


ActorDep = Annotated[str, Depends(require_actor)]


def ensure_project_member(
    context: AppContext, project_id: str, actor_id: str
) -> None:
    '''项目存在时要求操作者是成员；项目不存在交给 Access 报 404。'''

    members = context.access.get_project_members(
        GetProjectMembers(project_id=project_id)
    )
    if not any(member.user_id == actor_id for member in members):
        raise ApiError(
            403,
            'FORBIDDEN',
            f'user {actor_id!r} is not a member of project {project_id!r}',
        )


def require_project_member(
    project_id: str, actor: ActorDep, context: ContextDep
) -> str:
    ensure_project_member(context, project_id, actor)
    return actor


ProjectMemberDep = Annotated[str, Depends(require_project_member)]


def require_library_node_member(
    node_id: str, actor: ActorDep, context: ContextDep
) -> str:
    project_id = context.library.get_node_project(
        GetNodeProject(node_id=node_id)
    )
    ensure_project_member(context, project_id, actor)
    return actor


LibraryNodeMemberDep = Annotated[
    str, Depends(require_library_node_member)
]


def require_testpoint_member(
    testpoint_id: str, actor: ActorDep, context: ContextDep
) -> str:
    return require_library_node_member(testpoint_id, actor, context)


TestpointMemberDep = Annotated[str, Depends(require_testpoint_member)]


def require_session_member(
    session_id: str, actor: ActorDep, context: ContextDep
) -> str:
    project_id = context.agent.session_project_id(
        GetSessionProject(session_id=session_id)
    )
    if project_id is None:
        raise SessionNotFound(session_id)
    ensure_project_member(context, project_id, actor)
    return actor


SessionMemberDep = Annotated[str, Depends(require_session_member)]


def task_project_id(task_id: str, context: AppContext) -> str:
    task = context.task.planning.get_task_detail(task_id)
    if task is None:
        raise TaskNotFound(task_id)
    return task.project_id


def ensure_task_member(
    context: AppContext, task_id: str, actor_id: str
) -> None:
    ensure_project_member(
        context, task_project_id(task_id, context), actor_id
    )


def run_project_id(run_id: str, context: AppContext) -> str:
    run = context.task.results.get_run(GetRun(run_id=run_id))
    return task_project_id(run.task_id, context)


def ensure_run_member(
    context: AppContext, run_id: str, actor_id: str
) -> None:
    ensure_project_member(
        context, run_project_id(run_id, context), actor_id
    )


def require_run_member(
    run_id: str, actor: ActorDep, context: ContextDep
) -> str:
    ensure_run_member(context, run_id, actor)
    return actor


RunMemberDep = Annotated[str, Depends(require_run_member)]


def accessible_project_ids(context: AppContext, actor_id: str) -> set[str]:
    return {
        project.project_id
        for project in context.access.get_user_projects(
            GetUserProjects(user_id=actor_id)
        )
    }


def _bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    parts = authorization.strip().split()
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        return None
    return parts[1]
