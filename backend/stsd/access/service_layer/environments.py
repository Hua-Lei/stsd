'''Access 项目环境配置用例。

环境集合以 ``ProjectEnvironments`` 值对象保存在 ``projects.web_config``，
服务层只负责命令校验、成员/项目查询与事务边界。
'''

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stsd.access.command import (
    AddProjectEnvironment,
    GetProjectConfigRaw,
    ListProjectEnvironments,
    RemoveProjectEnvironment,
    UpdateProjectEnvironment,
)
from stsd.access.domain.errors import (
    DuplicateEnvironment,
    EnvironmentNotFound,
    InvalidArgument,
)
from stsd.access.domain.model import new_id
from stsd.access.service_layer.common import (
    _require_actor,
    _require_project,
    _require_text,
)
from stsd.access.service_layer.unit_of_work import AbstractUnitOfWork
from stsd.access.service_layer.views import (
    ProjectConfigView,
    ProjectEnvironmentsView,
    ProjectEnvironmentView,
)
from stsd.shared.env_config import (
    EnvironmentConfig,
    InvalidEnvironmentConfig,
    ProjectEnvironments,
)


def add_project_environment(
    uow: AbstractUnitOfWork, command: AddProjectEnvironment
) -> ProjectEnvironmentView:
    '''AddProjectEnvironment：新增一条环境配置。'''
    _require_actor(command.actor_id)
    payload, is_default = _environment_payload(
        command.environment, generate_id=True
    )
    try:
        environment = _parse_environment(payload).merge_secrets(None)
    except InvalidEnvironmentConfig as exc:
        raise InvalidArgument(str(exc)) from exc

    with uow:
        project = _require_project(uow, command.project_id)
        if project.web_config.get(environment.id) is not None:
            raise DuplicateEnvironment(project.project_id, environment.id)
        project.add_environment(
            environment, set_default=is_default is True
        )
        uow.access.save(project)
        uow.commit()
        return _environment_view(environment)


def update_project_environment(
    uow: AbstractUnitOfWork, command: UpdateProjectEnvironment
) -> ProjectEnvironmentView:
    '''UpdateProjectEnvironment：按 env_id 整体替换一条环境。'''
    _require_actor(command.actor_id)
    env_id = _require_text(command.env_id, 'env_id')
    if not isinstance(command.environment, Mapping):
        raise InvalidArgument('environment must be a mapping')
    incoming_raw = dict(command.environment)
    is_default = incoming_raw.pop('is_default', None)
    if is_default is not None and not isinstance(is_default, bool):
        raise InvalidArgument('environment is_default must be a boolean')
    raw_id = incoming_raw.get('id')
    if raw_id is not None and (
        not isinstance(raw_id, str) or raw_id.strip() != env_id
    ):
        raise InvalidArgument('environment id does not match path env_id')

    with uow:
        project = _require_project(uow, command.project_id)
        old = project.web_config.get(env_id)
        if old is None:
            raise EnvironmentNotFound(project.project_id, env_id)
        old_dict = old.to_dict()
        incoming_raw['id'] = env_id
        for field in ('name', 'base_url', 'target_version', 'allow_trial'):
            if field not in incoming_raw:
                incoming_raw[field] = old_dict[field]
        for field in ('variables', 'hooks', 'auth_profiles'):
            if field not in incoming_raw:
                incoming_raw[field] = old_dict[field]
        incoming = _parse_environment(incoming_raw)

        previous_default = project.web_config.default_env_id
        try:
            updated = project.web_config.update(
                env_id, incoming, set_default=is_default is True
            )
        except InvalidEnvironmentConfig as exc:
            raise InvalidArgument(str(exc)) from exc
        if is_default is False and previous_default == env_id:
            others = [
                env.id for env in updated.environments if env.id != env_id
            ]
            updated = ProjectEnvironments(
                environments=updated.environments,
                default_env_id=others[0] if others else env_id,
            )
        project.replace_environments(updated)
        uow.access.save(project)
        uow.commit()
        merged = updated.get(env_id) or incoming
        return _environment_view(merged)


def remove_project_environment(
    uow: AbstractUnitOfWork, command: RemoveProjectEnvironment
) -> ProjectEnvironmentsView:
    '''RemoveProjectEnvironment：删除一条环境；默认环境被删时顺延。'''
    _require_actor(command.actor_id)
    env_id = _require_text(command.env_id, 'env_id')

    with uow:
        project = _require_project(uow, command.project_id)
        if project.web_config.get(env_id) is None:
            raise EnvironmentNotFound(project.project_id, env_id)
        project.remove_environment(env_id)
        uow.access.save(project)
        uow.commit()
        return _environments_view(project.web_config)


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
            web_config=project.web_config.to_dict(),
        )


def _environment_payload(
    payload: object, *, generate_id: bool = False
) -> tuple[dict[str, Any], bool | None]:
    if not isinstance(payload, Mapping):
        raise InvalidArgument('environment must be a mapping')
    raw = dict(payload)
    is_default = raw.pop('is_default', None)
    if is_default is not None and not isinstance(is_default, bool):
        raise InvalidArgument('environment is_default must be a boolean')
    if raw.get('id') is None:
        if not generate_id:
            raise InvalidArgument('environment id is required')
        raw['id'] = f'env-{new_id()[:12]}'
    return raw, is_default


def _parse_environment(payload: Mapping[str, Any]) -> EnvironmentConfig:
    try:
        return EnvironmentConfig.from_dict(payload)
    except InvalidEnvironmentConfig as exc:
        raise InvalidArgument(str(exc)) from exc


def _environment_view(env: EnvironmentConfig) -> ProjectEnvironmentView:
    masked = env.masked_dict()
    return ProjectEnvironmentView(
        id=masked['id'],
        name=masked['name'],
        target_version=masked['target_version'],
        base_url=masked['base_url'],
        variables=dict(masked['variables']),
        hooks=dict(masked['hooks']),
        allow_trial=masked['allow_trial'],
        auth_profiles=dict(masked.get('auth_profiles', {})),
    )


def _environments_view(
    config: ProjectEnvironments,
) -> ProjectEnvironmentsView:
    return ProjectEnvironmentsView(
        default_env_id=config.default_env_id,
        environments=tuple(
            _environment_view(env) for env in config.environments
        ),
    )
