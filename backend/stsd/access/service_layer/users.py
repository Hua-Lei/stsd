'''Access 用户用例。'''

from __future__ import annotations

from stsd.access.command import (
    AuthenticateUser,
    CreateUser,
    GetUser,
    GetUserProjects,
)
from stsd.access.domain.errors import (
    DuplicateUserEmail,
    InvalidArgument,
    InvalidCredentials,
    UserNotFound,
)
from stsd.access.domain.model import User, UserInfo, new_id, now_utc
from stsd.access.domain.passwords import hash_password, verify_password
from stsd.access.service_layer.common import (
    _project_view,
    _require_actor,
    _require_text,
    _user_view,
)
from stsd.access.service_layer.unit_of_work import AbstractUnitOfWork
from stsd.access.service_layer.views import ProjectView, UserView


def create_user(uow: AbstractUnitOfWork, command: CreateUser) -> UserView:
    '''CreateUser：创建平台账号；密码只保存哈希。'''
    _require_actor(command.actor_id)
    if not isinstance(command.user_info, UserInfo):
        raise InvalidArgument('command.user_info must be a UserInfo')

    email = (
        command.user_info.email.strip()
        if command.user_info.email
        else None
    )
    with uow:
        if email is not None and uow.access.get_user_by_email(email) is not None:
            raise DuplicateUserEmail(email)
        user = User(
            user_id=new_id(),
            name=command.user_info.name.strip(),
            email=email or None,
            password_hash=hash_password(command.user_info.password),
            created_by=command.actor_id,
            created_at=now_utc(),
        )
        uow.access.save(user)
        uow.commit()
        return _user_view(user)


def authenticate_user(
    uow: AbstractUnitOfWork, command: AuthenticateUser
) -> UserView:
    '''AuthenticateUser：按邮箱和密码校验用户身份。'''

    email = _require_text(command.email, 'email')
    if not isinstance(command.password, str) or not command.password:
        raise InvalidCredentials()

    with uow:
        user = uow.access.get_user_by_email(email)
        if user is None or not verify_password(
            command.password, user.password_hash
        ):
            raise InvalidCredentials()
        return _user_view(user)


def get_user(uow: AbstractUnitOfWork, command: GetUser) -> UserView:
    '''get_user：按 user_id 读取用户资料。'''

    with uow:
        user = uow.access.get_user(command.user_id)
        if user is None:
            raise UserNotFound(command.user_id)
        return _user_view(user)


def get_user_projects(
    uow: AbstractUnitOfWork, command: GetUserProjects
) -> list[ProjectView]:
    '''get_user_projects：列出用户所属的全部项目。'''
    with uow:
        if uow.access.get_user(command.user_id) is None:
            raise UserNotFound(command.user_id)
        return [
            _project_view(project)
            for project in uow.access.list_user_projects(command.user_id)
        ]
