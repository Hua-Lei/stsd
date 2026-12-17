'''Access 应用层。

服务函数的形状按是否需要外部端口区分：

- 需要外部端口：``(uow, dep, command)``；
- 不需要外部端口：``(uow, command)``。

Access 当前没有外部端口，所以所有用例都是 ``(uow, command)``。``command``
是 ``command.py`` 中定义的命令或读请求对象，承载本次调用的全部业务字段。
每个函数对应一个事务。Access 没有复杂的业务流转：写操作只做参数与引用
完整性检查，读操作把聚合投影成读模型。
'''

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.exc import IntegrityError

from stsd.access.command import (
    AddProjectEnvironment,
    AddProjectVersion,
    AddProjectVersionDocument,
    AddUserToProject,
    AuthenticateUser,
    CreateProject,
    CreateUser,
    DeleteProject,
    GetProject,
    GetProjectConfigRaw,
    GetProjectMembers,
    GetUser,
    GetProjectVersion,
    GetProjectVersionDocument,
    GetUserProjects,
    ListProjectEnvironments,
    ListProjectVersionDocuments,
    ListProjectVersions,
    RemoveProjectEnvironment,
    RemoveProjectVersionDocument,
    RemoveUserFromProject,
    ReplaceProjectVersionDocs,
    UpdateProject,
    UpdateProjectEnvironment,
    UpdateProjectVersionDocument,
    UpdateProjectVersionScope,
)
from stsd.access.domain.errors import (
    DocumentNotFound,
    DuplicateEnvironment,
    DuplicateProjectVersion,
    DuplicateUserEmail,
    EnvironmentNotFound,
    InvalidArgument,
    InvalidCredentials,
    ProjectNotFound,
    ProjectVersionNotFound,
    UserNotFound,
)
from stsd.access.domain.passwords import hash_password, verify_password
from stsd.access.domain.model import (
    DOCUMENT_KINDS,
    REQUIREMENTS_MAX_CHARS,
    Document,
    Project,
    ProjectMember,
    ProjectVersion,
    User,
    UserInfo,
    VersionScope,
    new_id,
    now_utc,
)
from stsd.access.service_layer.unit_of_work import AbstractUnitOfWork
from stsd.access.service_layer.views import (
    DeleteProjectResult,
    DocumentSummaryView,
    DocumentView,
    ExclusionItemView,
    ProjectConfigView,
    ProjectEnvironmentView,
    ProjectEnvironmentsView,
    ProjectMemberView,
    ProjectVersionView,
    ProjectView,
    RemoveProjectMemberResult,
    ScopeItemView,
    UserView,
    VersionScopeView,
)
from stsd.shared.env_config import (
    get_environment,
    is_masked_value,
    is_multi_environment_config,
    mask_environment,
    merge_environment,
    merge_masked_web_config,
    normalize_web_config,
    valid_env_id,
)
from stsd.shared.openapi import (
    InvalidOpenAPISpec,
    validate_openapi_text,
)


# ---------------------------------------------------------------------------
# 写操作
# ---------------------------------------------------------------------------
def create_user(uow: AbstractUnitOfWork,
                command: CreateUser) -> UserView:
    '''CreateUser：创建平台账号；密码只保存哈希。'''
    _require_actor(command.actor_id)
    if not isinstance(command.user_info, UserInfo):
        raise InvalidArgument('command.user_info must be a UserInfo')

    email = command.user_info.email.strip() if command.user_info.email else None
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


def authenticate_user(uow: AbstractUnitOfWork,
                      command: AuthenticateUser) -> UserView:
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


def create_project(uow: AbstractUnitOfWork,
                   command: CreateProject) -> ProjectView:
    '''CreateProject：创建项目并保存链接 Web 的基本配置。'''
    _require_actor(command.actor_id)
    name = _require_text(command.project_name, 'project_name')
    raw_config = _normalize_web_config(command.web_config)
    # 创建项目时不要求预置环境，省略 web_config 即得到空环境列表。
    config = (
        merge_masked_web_config(
            {}, _require_multi_environment_config(raw_config)
        )
        if raw_config
        else {'environments': [], 'default_env_id': ''}
    )

    project = Project(
        project_id=new_id(),
        name=name,
        web_config=config,
        created_by=command.actor_id,
        created_at=now_utc(),
    )
    with uow:
        uow.access.save(project)
        if uow.access.get_user(command.actor_id) is not None:
            uow.access.save(ProjectMember(
                project_id=project.project_id,
                user_id=command.actor_id,
                added_by=command.actor_id,
                added_at=now_utc(),
            ))
        uow.commit()
        return _project_view(project)


def update_project(uow: AbstractUnitOfWork,
                   command: UpdateProject) -> ProjectView:
    '''UpdateProject：修改项目名称和/或 Web 配置。'''
    _require_actor(command.actor_id)
    if command.project_name is None and command.web_config is None:
        raise InvalidArgument(
            'project_name or web_config is required'
        )
    name = (
        _require_text(command.project_name, 'project_name')
        if command.project_name is not None else None
    )
    config = (
        _require_multi_environment_config(
            _normalize_web_config(command.web_config)
        )
        if command.web_config is not None else None
    )

    with uow:
        project = _require_project(uow, command.project_id)
        if name is not None:
            project.name = name
        if config is not None:
            # 兜底合并：绝不把前端回传的脱敏占位符当成新值落盘。
            project.web_config = merge_masked_web_config(
                project.web_config, config
            )
        uow.access.save(project)
        uow.commit()
        return _project_view(project)


def delete_project(uow: AbstractUnitOfWork,
                   command: DeleteProject) -> DeleteProjectResult:
    '''DeleteProject：删除项目及其版本和成员关系。

    其他模块按 ``project_id`` 保存的数据由装配层负责清理。
    '''
    _require_actor(command.actor_id)
    with uow:
        _require_project(uow, command.project_id)
        uow.access.delete_project(command.project_id)
        uow.commit()
        return DeleteProjectResult(
            project_id=command.project_id, deleted=True
        )


def add_project_version(uow: AbstractUnitOfWork,
                        command: AddProjectVersion) -> ProjectVersionView:
    '''AddProjectVersion：添加项目版本及其全部文档。

    版本号添加后不可修改，版本本身不可删除；文档之后可以通过
    ``AddProjectVersionDocument`` / ``UpdateProjectVersionDocument`` /
    ``RemoveProjectVersionDocument`` 各自增删改。
    '''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    normalized_docs = _normalize_docs(command.docs)
    scope = VersionScope.from_dict(command.scope)

    with uow:
        _require_project(uow, command.project_id)
        if uow.access.get_project_version(
            command.project_id, proj_ver
        ) is not None:
            raise DuplicateProjectVersion(command.project_id, proj_ver)

        version = ProjectVersion(
            project_id=command.project_id,
            proj_ver=proj_ver,
            docs=normalized_docs,
            created_by=command.actor_id,
            created_at=now_utc(),
            scope=scope,
        )
        try:
            uow.access.save(version)
            uow.commit()
        except IntegrityError as exc:
            # 并发添加同一版本时，唯一约束会兜底。
            raise DuplicateProjectVersion(command.project_id, proj_ver) from exc
        return _version_view(version)


def replace_project_version_docs(
    uow: AbstractUnitOfWork,
    command: ReplaceProjectVersionDocs,
) -> ProjectVersionView:
    '''ReplaceProjectVersionDocs：整体替换版本下的文档列表。

    用于按用户勾选删除文档，或一次提交多份文档；版本号本身仍不可修改。
    '''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    normalized_docs = _normalize_docs(command.docs)

    with uow:
        _require_project(uow, command.project_id)
        version = uow.access.get_project_version(
            command.project_id, proj_ver
        )
        if version is None:
            raise ProjectVersionNotFound(command.project_id, proj_ver)
        version.docs = normalized_docs
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def add_project_version_document(
    uow: AbstractUnitOfWork,
    command: AddProjectVersionDocument,
) -> ProjectVersionView:
    '''AddProjectVersionDocument：向版本追加一份新文档。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    _require_document_kind(command.kind)
    document = Document(
        kind=command.kind, text=command.text, name=command.name
    )
    _validate_document_for_write(document)

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        _ensure_unique_doc_ids((*version.docs, document))
        version.docs = (*version.docs, document)
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def update_project_version_document(
    uow: AbstractUnitOfWork,
    command: UpdateProjectVersionDocument,
) -> ProjectVersionView:
    '''UpdateProjectVersionDocument：按 doc_id 替换单份文档的内容与名称。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    doc_id = _require_text(command.doc_id, 'doc_id')

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        index = _document_index(version, command.project_id, doc_id)
        existing = version.docs[index]
        name = existing.name if command.name is None else command.name
        document = Document(
            kind=existing.kind,
            text=command.text,
            doc_id=doc_id,
            name=name,
        )
        _validate_document_for_write(document)
        version.docs = (
            *version.docs[:index],
            document,
            *version.docs[index + 1 :],
        )
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def remove_project_version_document(
    uow: AbstractUnitOfWork,
    command: RemoveProjectVersionDocument,
) -> ProjectVersionView:
    '''RemoveProjectVersionDocument：按 doc_id 删除单份文档。

    文档不存在时按幂等处理，返回当前版本读模型。
    '''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    doc_id = _require_text(command.doc_id, 'doc_id')

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        remaining = tuple(
            doc for doc in version.docs if doc.doc_id != doc_id
        )
        if len(remaining) == len(version.docs):
            return _version_view(version)
        version.docs = remaining
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def update_project_version_scope(
    uow: AbstractUnitOfWork,
    command: UpdateProjectVersionScope,
) -> ProjectVersionView:
    '''UpdateProjectVersionScope：更新项目版本的本轮测试范围与排除项。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    scope = VersionScope.from_dict(command.scope)

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        version.scope = scope
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


# ---------------------------------------------------------------------------
# 环境配置（存在 projects.web_config 的 JSON 里，不单独建表）
# ---------------------------------------------------------------------------
def add_project_environment(
    uow: AbstractUnitOfWork, command: AddProjectEnvironment
) -> ProjectEnvironmentView:
    '''AddProjectEnvironment：新增一条环境配置。'''

    _require_actor(command.actor_id)
    payload = _validate_environment_input(
        command.environment, generate_id=True
    )

    with uow:
        project = _require_project(uow, command.project_id)
        config = normalize_web_config(project.web_config)
        if get_environment(config, payload['id']) is not None:
            raise DuplicateEnvironment(project.project_id, payload['id'])
        env = merge_environment(None, payload, env_id=payload['id'])
        config['environments'].append(env)
        if payload['is_default'] or not _has_valid_default(config):
            config['default_env_id'] = env['id']
        project.web_config = config
        uow.access.save(project)
        uow.commit()
        return _environment_view(mask_environment(env))


def update_project_environment(
    uow: AbstractUnitOfWork, command: UpdateProjectEnvironment
) -> ProjectEnvironmentView:
    '''UpdateProjectEnvironment：按 env_id 整体替换一条环境。'''

    _require_actor(command.actor_id)
    env_id = _require_text(command.env_id, 'env_id')
    if not isinstance(command.environment, Mapping):
        raise InvalidArgument('environment must be a mapping')

    with uow:
        project = _require_project(uow, command.project_id)
        config = normalize_web_config(project.web_config)
        old_env = get_environment(config, env_id)
        if old_env is None:
            raise EnvironmentNotFound(project.project_id, env_id)
        # PUT 未出现的顶层字段沿用旧值；variables / hooks 内部按键三态处理。
        incoming = dict(command.environment)
        for field in ('name', 'base_url', 'target_version', 'allow_trial'):
            if field not in incoming:
                incoming[field] = old_env.get(field)
        for field in ('variables', 'hooks'):
            if field not in incoming:
                incoming[field] = old_env.get(field, {})
        payload = _validate_environment_input(incoming, env_id=env_id)
        merged = merge_environment(old_env, payload, env_id=env_id)
        config['environments'] = [
            merged if env.get('id') == env_id else env
            for env in config['environments']
        ]
        if payload['is_default'] is True:
            config['default_env_id'] = env_id
        elif (
            payload['is_default'] is False
            and config.get('default_env_id') == env_id
        ):
            others = [
                env['id']
                for env in config['environments']
                if env.get('id') != env_id
            ]
            config['default_env_id'] = others[0] if others else ''
        if not _has_valid_default(config):
            config['default_env_id'] = (
                config['environments'][0]['id']
                if config['environments'] else ''
            )
        project.web_config = config
        uow.access.save(project)
        uow.commit()
        return _environment_view(mask_environment(merged))


def remove_project_environment(
    uow: AbstractUnitOfWork, command: RemoveProjectEnvironment
) -> ProjectEnvironmentsView:
    '''RemoveProjectEnvironment：删除一条环境；默认环境被删时顺延。'''

    _require_actor(command.actor_id)
    env_id = _require_text(command.env_id, 'env_id')

    with uow:
        project = _require_project(uow, command.project_id)
        config = normalize_web_config(project.web_config)
        if get_environment(config, env_id) is None:
            raise EnvironmentNotFound(project.project_id, env_id)
        remaining = [
            env for env in config['environments'] if env.get('id') != env_id
        ]
        config['environments'] = remaining
        if not _has_valid_default(config):
            config['default_env_id'] = (
                remaining[0]['id'] if remaining else ''
            )
        project.web_config = config
        uow.access.save(project)
        uow.commit()
        return _environments_view(config)


def list_project_environments(
    uow: AbstractUnitOfWork, query: ListProjectEnvironments
) -> ProjectEnvironmentsView:
    '''list_project_environments：列出环境配置（敏感值脱敏）。'''

    with uow:
        project = _require_project(uow, query.project_id)
        return _environments_view(project.web_config)


def get_project_config_raw(
    uow: AbstractUnitOfWork, query: GetProjectConfigRaw
) -> ProjectConfigView:
    '''内部读端口：返回项目 web_config 的明文副本，不挂 HTTP 路由。'''

    with uow:
        project = _require_project(uow, query.project_id)
        return ProjectConfigView(
            project_id=project.project_id,
            web_config=json.loads(json.dumps(project.web_config)),
        )


def add_user_to_project(uow: AbstractUnitOfWork,
                        command: AddUserToProject) -> ProjectMemberView:
    '''AddUserToProject：把已有用户加入项目。

    用户必须已经存在；重复添加按幂等处理，返回已有的成员关系。
    '''
    _require_actor(command.actor_id)
    target_user_id = _require_text(
        command.target_user_id, 'target_user_id'
    )

    with uow:
        _require_project(uow, command.project_id)
        user = uow.access.get_user(target_user_id)
        if user is None:
            raise UserNotFound(target_user_id)

        existing = uow.access.get_member(
            command.project_id, target_user_id
        )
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
            # 并发重复添加：回滚后读取已存在的成员关系。
            uow.rollback()
            existing = uow.access.get_member(
                command.project_id, target_user_id
            )
            if existing is None:
                raise
            return _member_view(user, existing)
        return _member_view(user, member)


def remove_user_from_project(
    uow: AbstractUnitOfWork,
    command: RemoveUserFromProject,
) -> RemoveProjectMemberResult:
    '''RemoveUserFromProject：把用户移出项目，不删除用户本身。

    成员关系不存在时按幂等处理，返回 ``removed=False``。
    '''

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


# ---------------------------------------------------------------------------
# 读接口
# ---------------------------------------------------------------------------
def get_user(uow: AbstractUnitOfWork, command: GetUser) -> UserView:
    '''get_user：按 user_id 读取用户资料。'''

    with uow:
        user = uow.access.get_user(command.user_id)
        if user is None:
            raise UserNotFound(command.user_id)
        return _user_view(user)


def get_user_projects(uow: AbstractUnitOfWork,
                      command: GetUserProjects) -> list[ProjectView]:
    '''get_user_projects：列出用户所属的全部项目。'''
    with uow:
        if uow.access.get_user(command.user_id) is None:
            raise UserNotFound(command.user_id)
        return [_project_view(project)
                for project in uow.access.list_user_projects(command.user_id)]


def get_project(uow: AbstractUnitOfWork,
                command: GetProject) -> ProjectView:
    '''get_project：按 project_id 读取项目的基本配置。'''
    with uow:
        return _project_view(_require_project(uow, command.project_id))


def get_project_members(uow: AbstractUnitOfWork,
                        command: GetProjectMembers) -> list[ProjectMemberView]:
    '''get_project_members：列出项目成员及成员关系。'''
    with uow:
        _require_project(uow, command.project_id)
        return [_member_view(user, member)
                for user, member in uow.access.list_project_members(
                    command.project_id)]


def list_project_versions(uow: AbstractUnitOfWork,
                          command: ListProjectVersions) -> list[str]:
    '''list_project_versions：列出项目的全部版本，供界面选择。'''
    with uow:
        _require_project(uow, command.project_id)
        return uow.access.list_project_versions(command.project_id)


def get_project_version(uow: AbstractUnitOfWork,
                        command: GetProjectVersion) -> ProjectVersionView:
    '''get_project_version：返回版本及其全部文档，不存在时报不存在。'''
    with uow:
        _require_project(uow, command.project_id)
        version = uow.access.get_project_version(
            command.project_id, command.proj_ver
        )
        if version is None:
            raise ProjectVersionNotFound(command.project_id, command.proj_ver)
        return _version_view(version)


def list_project_version_documents(
    uow: AbstractUnitOfWork,
    query: ListProjectVersionDocuments,
) -> list[DocumentSummaryView]:
    '''list_project_version_documents：返回文档目录（不含正文）。'''
    with uow:
        version = _require_version(uow, query.project_id, query.proj_ver)
        return [_document_summary(doc) for doc in version.docs]


def get_project_version_document(
    uow: AbstractUnitOfWork,
    query: GetProjectVersionDocument,
) -> DocumentView:
    '''get_project_version_document：按 doc_id 读取单份文档。'''
    doc_id = _require_text(query.doc_id, 'doc_id')
    with uow:
        version = _require_version(uow, query.project_id, query.proj_ver)
        index = _document_index(version, query.project_id, doc_id)
        return _document_view(version.docs[index])


# ---------------------------------------------------------------------------
# 内部辅助
# ---------------------------------------------------------------------------
def _require_actor(actor_id: str) -> None:
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise InvalidArgument('actor_id must not be empty')


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f'{field} must not be empty')
    return value.strip()


def _require_project(uow: AbstractUnitOfWork, project_id: str) -> Project:
    project = uow.access.get_project(project_id)
    if project is None:
        raise ProjectNotFound(project_id)
    return project


def _require_multi_environment_config(
    config: Mapping[str, Any],
) -> dict[str, Any]:
    '''项目 web_config 只接受多环境格式，不再兼容旧的平铺单环境结构。'''

    if not is_multi_environment_config(config):
        raise InvalidArgument(
            "web_config must be multi-environment format with an "
            "'environments' list"
        )
    environments = config['environments']
    seen: set[str] = set()
    for item in environments:
        if not isinstance(item, Mapping):
            raise InvalidArgument('each environment must be a mapping')
        raw_id = item.get('id')
        if not isinstance(raw_id, str) or not valid_env_id(raw_id):
            raise InvalidArgument(
                'environment id must match [A-Za-z0-9_.-]{1,64}'
            )
        env_id = raw_id.strip()
        if env_id in seen:
            raise InvalidArgument(f'duplicate environment id {env_id!r}')
        seen.add(env_id)
    default_id = config.get('default_env_id')
    if default_id is not None and not isinstance(default_id, str):
        raise InvalidArgument('default_env_id must be a string')
    if isinstance(default_id, str) and default_id and default_id not in seen:
        raise InvalidArgument(
            f'default_env_id {default_id!r} does not reference an environment'
        )
    return dict(config)


def _has_valid_default(config: Mapping[str, Any]) -> bool:
    default_id = config.get('default_env_id')
    return (
        isinstance(default_id, str)
        and bool(default_id)
        and get_environment(config, default_id) is not None
    )


def _environment_view(env: Mapping[str, Any]) -> ProjectEnvironmentView:
    return ProjectEnvironmentView(
        id=str(env.get('id', '')),
        name=str(env.get('name', '')),
        target_version=str(env.get('target_version', '')),
        base_url=str(env.get('base_url', '')),
        variables=dict(env.get('variables') or {}),
        hooks=dict(env.get('hooks') or {}),
        allow_trial=bool(env.get('allow_trial', True)),
    )


def _environments_view(raw_config: object) -> ProjectEnvironmentsView:
    config = normalize_web_config(raw_config)
    return ProjectEnvironmentsView(
        default_env_id=str(config.get('default_env_id') or ''),
        environments=tuple(
            _environment_view(mask_environment(env))
            for env in config['environments']
        ),
    )


def _validate_environment_input(
    payload: object,
    *,
    env_id: str | None = None,
    generate_id: bool = False,
) -> dict[str, Any]:
    '''校验环境写入载荷；None / 脱敏占位符的语义交给合并函数。'''

    if not isinstance(payload, Mapping):
        raise InvalidArgument('environment must be a mapping')

    raw_id = payload.get('id')
    if raw_id is not None and env_id is not None:
        if not isinstance(raw_id, str) or raw_id.strip() != env_id:
            raise InvalidArgument('environment id does not match path env_id')
    chosen_id = env_id if env_id is not None else raw_id
    if chosen_id is None:
        if not generate_id:
            raise InvalidArgument('environment id is required')
        chosen_id = f'env-{new_id()[:12]}'
    if not isinstance(chosen_id, str) or not valid_env_id(chosen_id):
        raise InvalidArgument(
            'environment id must match [A-Za-z0-9_.-]{1,64}'
        )
    chosen_id = chosen_id.strip()

    def _string_field(field: str) -> str:
        value = payload.get(field, '')
        if value is None:
            return ''
        if not isinstance(value, str):
            raise InvalidArgument(f'environment {field} must be a string')
        return value

    variables = payload.get('variables', {})
    if variables is None:
        variables = {}
    if not isinstance(variables, Mapping):
        raise InvalidArgument('environment variables must be a mapping')
    for key, value in variables.items():
        if not isinstance(key, str) or not key.strip():
            raise InvalidArgument(
                'environment variable names must be non-empty strings'
            )
        if value is None or isinstance(value, str) or is_masked_value(value):
            continue
        raise InvalidArgument(
            f'environment variable {key!r} must be a string, null or '
            'a masked placeholder'
        )

    hooks = payload.get('hooks', {})
    if hooks is None:
        hooks = {}
    if not isinstance(hooks, Mapping):
        raise InvalidArgument('environment hooks must be a mapping')
    clean_hooks: dict[str, Any] = {}
    for name, spec in hooks.items():
        if not isinstance(name, str) or not name:
            raise InvalidArgument('hook names must be non-empty strings')
        if spec is None:
            continue
        if not isinstance(spec, Mapping):
            raise InvalidArgument(f'hook {name!r} must be a mapping')
        headers = spec.get('headers')
        if headers is not None:
            if not isinstance(headers, Mapping):
                raise InvalidArgument(
                    f'hook {name!r} headers must be a mapping'
                )
            for header, value in headers.items():
                if not isinstance(header, str) or not header:
                    raise InvalidArgument(
                        'hook header names must be non-empty strings'
                    )
                if value is None or isinstance(value, str) or is_masked_value(
                    value
                ):
                    continue
                raise InvalidArgument(
                    f'hook {name!r} header {header!r} must be a string, '
                    'null or a masked placeholder'
                )
        clean_hooks[name] = json.loads(json.dumps(dict(spec)))

    allow_trial = payload.get('allow_trial', True)
    if not isinstance(allow_trial, bool):
        raise InvalidArgument('environment allow_trial must be a boolean')
    is_default = payload.get('is_default')
    if is_default is not None and not isinstance(is_default, bool):
        raise InvalidArgument('environment is_default must be a boolean')

    return {
        'id': chosen_id,
        'name': _string_field('name'),
        'base_url': _string_field('base_url'),
        'target_version': _string_field('target_version'),
        'variables': dict(variables),
        'hooks': clean_hooks,
        'allow_trial': allow_trial,
        'is_default': is_default,
    }


def _normalize_web_config(web_config: Mapping[str, Any]) -> dict[str, Any]:
    '''确保配置是 JSON 对象，并做一次深拷贝。'''
    if not isinstance(web_config, Mapping):
        raise InvalidArgument('web_config must be a mapping')
    try:
        normalized = json.loads(
            json.dumps(dict(web_config), ensure_ascii=False)
        )
    except (TypeError, ValueError) as exc:
        raise InvalidArgument('web_config must be JSON serializable') from exc
    if not isinstance(normalized, dict):
        raise InvalidArgument('web_config must serialize to a JSON object')
    return normalized


def _validate_document_for_write(document: Document) -> None:
    '''写命令入口的文档校验：长度上限与 OpenAPI 骨架。

    只在写入路径调用；历史存量数据反序列化时不跑这段，避免脏数据把
    读接口带崩。
    '''
    if document.kind == 'requirements' and len(document.text) > (
        REQUIREMENTS_MAX_CHARS
    ):
        raise InvalidArgument(
            'requirements document exceeds maximum length of '
            f'{REQUIREMENTS_MAX_CHARS} characters'
        )
    if document.kind == 'openapi':
        try:
            validate_openapi_text(document.text)
        except InvalidOpenAPISpec as exc:
            raise InvalidArgument(
                f'invalid openapi document: {exc}'
            ) from exc


def _ensure_unique_doc_ids(documents: Sequence[Document]) -> None:
    seen: set[str] = set()
    for document in documents:
        if document.doc_id in seen:
            raise InvalidArgument(
                f'duplicate document doc_id {document.doc_id!r}'
            )
        seen.add(document.doc_id)


def _require_version(
    uow: AbstractUnitOfWork, project_id: str, proj_ver: str
) -> ProjectVersion:
    _require_project(uow, project_id)
    version = uow.access.get_project_version(project_id, proj_ver)
    if version is None:
        raise ProjectVersionNotFound(project_id, proj_ver)
    return version


def _document_index(
    version: ProjectVersion, project_id: str, doc_id: str
) -> int:
    for index, document in enumerate(version.docs):
        if document.doc_id == doc_id:
            return index
    raise DocumentNotFound(project_id, version.proj_ver, doc_id)


def _require_document_kind(kind: str) -> None:
    if kind not in DOCUMENT_KINDS:
        raise InvalidArgument(
            f'document kind must be one of {DOCUMENT_KINDS}'
        )


def _normalize_docs(docs: Sequence[Document]) -> tuple[Document, ...]:
    if isinstance(docs, (str, bytes)) or not isinstance(docs, Sequence):
        raise InvalidArgument('docs must be a sequence of Document')
    normalized: list[Document] = []
    for doc in docs:
        if not isinstance(doc, Document):
            raise InvalidArgument('each document must be a Document')
        _validate_document_for_write(doc)
        normalized.append(doc)
    _ensure_unique_doc_ids(normalized)
    return tuple(normalized)


def _user_view(user: User) -> UserView:
    return UserView(user_id=user.user_id, name=user.name, email=user.email)


def _project_view(project: Project) -> ProjectView:
    return ProjectView(
        project_id=project.project_id,
        name=project.name,
        web_config=json.loads(json.dumps(project.web_config)),
        created_at=project.created_at,
    )


def _member_view(user: User, member: ProjectMember) -> ProjectMemberView:
    return ProjectMemberView(
        project_id=member.project_id,
        user_id=user.user_id,
        name=user.name,
        email=user.email,
        added_by=member.added_by,
        added_at=member.added_at,
    )


def _version_view(version: ProjectVersion) -> ProjectVersionView:
    return ProjectVersionView(
        project_id=version.project_id,
        proj_ver=version.proj_ver,
        docs=tuple(_document_view(doc) for doc in version.docs),
        created_at=version.created_at,
        scope=_scope_view(getattr(version, 'scope', None)),
    )


def _scope_view(scope: VersionScope | None) -> VersionScopeView:
    resolved = scope if isinstance(scope, VersionScope) else VersionScope()
    return VersionScopeView(
        summary=resolved.summary,
        in_scope=tuple(
            ScopeItemView(
                kind=item.kind,
                ref=item.ref,
                title=item.title,
                note=item.note,
            )
            for item in resolved.in_scope
        ),
        exclusions=tuple(
            ExclusionItemView(
                target=item.target,
                reason=item.reason,
            )
            for item in resolved.exclusions
        ),
    )


def _document_view(document: Document) -> DocumentView:
    return DocumentView(
        doc_id=document.doc_id,
        name=document.name,
        kind=document.kind,
        text=document.text,
    )


def _document_summary(document: Document) -> DocumentSummaryView:
    return DocumentSummaryView(
        doc_id=document.doc_id,
        name=document.name,
        kind=document.kind,
        char_count=len(document.text),
    )
