'''Access 项目与成员用例。'''

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from stsd.access.command import (
    AddUserToProject,
    CreateProject,
    DeleteProject,
    GetProject,
    GetProjectMembers,
    RemoveUserFromProject,
    UpdateProject,
)
from stsd.access.domain.errors import (
    InvalidArgument,
    UserNotFound,
)
from stsd.access.domain.model import (
    Project,
    ProjectMember,
    new_id,
    now_utc,
)
from stsd.access.service_layer.common import (
    _member_view,
    _normalize_web_config,
    _project_view,
    _require_actor,
    _require_project,
    _require_text,
    merge_project_environments,
    parse_project_environments,
)
from stsd.access.service_layer.unit_of_work import AbstractUnitOfWork
from stsd.access.service_layer.views import (
    DeleteProjectResult,
    ProjectMemberView,
    ProjectView,
    RemoveProjectMemberResult,
)
from stsd.shared.env_config import ProjectEnvironments


def create_project(
    uow: AbstractUnitOfWork, command: CreateProject
) -> ProjectView:
    '''CreateProject：创建项目并保存链接 Web 的基本配置。'''
    _require_actor(command.actor_id)
    name = _require_text(command.project_name, 'project_name')
    raw_config = _normalize_web_config(command.web_config)
    if raw_config:
        environments = merge_project_environments(
            parse_project_environments(
                raw_config, require_environments=True
            ),
            ProjectEnvironments(),
        )
    else:
        environments = ProjectEnvironments()

    project = Project(
        project_id=new_id(),
        name=name,
        web_config=environments,
        created_by=command.actor_id,
        created_at=now_utc(),
    )
    with uow:
        uow.access.save(project)
        if uow.access.get_user(command.actor_id) is not None:
            uow.access.save(
                ProjectMember(
                    project_id=project.project_id,
                    user_id=command.actor_id,
                    added_by=command.actor_id,
                    added_at=now_utc(),
                )
            )
        uow.commit()
        return _project_view(project)


def update_project(
    uow: AbstractUnitOfWork, command: UpdateProject
) -> ProjectView:
    '''UpdateProject：修改项目名称和/或 Web 配置。'''
    _require_actor(command.actor_id)
    if command.project_name is None and command.web_config is None:
        raise InvalidArgument('project_name or web_config is required')
    name = (
        _require_text(command.project_name, 'project_name')
        if command.project_name is not None
        else None
    )
    incoming = (
        parse_project_environments(
            _normalize_web_config(command.web_config),
            require_environments=True,
        )
        if command.web_config is not None
        else None
    )

    with uow:
        project = _require_project(uow, command.project_id)
        if name is not None:
            project.name = name
        if incoming is not None:
            project.replace_environments(
                merge_project_environments(incoming, project.web_config)
            )
        uow.access.save(project)
        uow.commit()
        return _project_view(project)


def delete_project(
    uow: AbstractUnitOfWork, command: DeleteProject
) -> DeleteProjectResult:
    '''DeleteProject：删除项目及其版本和成员关系。'''
    _require_actor(command.actor_id)
    with uow:
        _require_project(uow, command.project_id)
        uow.access.delete_project(command.project_id)
        uow.commit()
        return DeleteProjectResult(
            project_id=command.project_id, deleted=True
        )


def add_user_to_project(
    uow: AbstractUnitOfWork, command: AddUserToProject
) -> ProjectMemberView:
    '''AddUserToProject：把已有用户加入项目，重复添加幂等。'''
    _require_actor(command.actor_id)
    target_user_id = _require_text(
        command.target_user_id, 'target_user_id'
    )

    with uow:
        _require_project(uow, command.project_id)
        user = uow.access.get_user(target_user_id)
        if user is None:
            raise UserNotFound(target_user_id)

        existing = uow.access.get_member(command.project_id, target_user_id)
        if existing is not None:
            return _member_view(user, existing)

        member = ProjectMember(
            project_id=command.project_id,
            user_id=target_user_id,
            added_by=command.actor_id,
            added_at=now_utc(),
        )
        try:
            uow.access.save(member)
            uow.commit()
        except IntegrityError:
            uow.rollback()
            existing = uow.access.get_member(
                command.project_id, target_user_id
            )
            if existing is None:
                raise
            return _member_view(user, existing)
        return _member_view(user, member)


def remove_user_from_project(
    uow: AbstractUnitOfWork, command: RemoveUserFromProject
) -> RemoveProjectMemberResult:
    '''RemoveUserFromProject：把用户移出项目，不删除用户本身。'''
    _require_actor(command.actor_id)
    target_user_id = _require_text(
        command.target_user_id, 'target_user_id'
    )

    with uow:
        _require_project(uow, command.project_id)
        removed = uow.access.delete_member(
            command.project_id, target_user_id
        )
        if removed:
            uow.commit()
        return RemoveProjectMemberResult(
            project_id=command.project_id,
            user_id=target_user_id,
            removed=removed,
        )


def get_project(
    uow: AbstractUnitOfWork, command: GetProject
) -> ProjectView:
    '''get_project：按 project_id 读取项目的基本配置。'''
    with uow:
        return _project_view(_require_project(uow, command.project_id))


def get_project_members(
    uow: AbstractUnitOfWork, command: GetProjectMembers
) -> list[ProjectMemberView]:
    '''get_project_members：列出项目成员及成员关系。'''
    with uow:
        _require_project(uow, command.project_id)
        return [
            _member_view(user, member)
            for user, member in uow.access.list_project_members(
                command.project_id
            )
        ]
