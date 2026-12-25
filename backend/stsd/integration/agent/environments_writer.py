'''Agent 环境写端口的 Access 适配。

Agent 只能写入环境结构与鉴权骨架：调用 Access 前，集成层统一清洗所有命中
敏感名称的变量、钩子请求头、鉴权 Token/请求头/请求体字段。更新已有环境时
已有的敏感字段转成 ``None`` 交给后端 ``merge_secrets`` 保留旧密文；新建环境
或原本不存在的敏感字段落为空字符串作为待补填占位。返回脱敏环境视图，并
附带 ``unconfigured_secrets`` 指出仍需用户补填的凭据路径。
'''

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stsd.access import (
    AccessApp,
    AccessError,
    AddProjectEnvironment,
    ListProjectEnvironments,
    UpdateProjectEnvironment,
)
from stsd.agent.errors import ToolFailure
from stsd.agent.ports import EnvironmentWriter
from stsd.shared.env_config import is_sensitive_name


class AccessEnvironmentWriter(EnvironmentWriter):
    '''用 Access 的环境写接口实现 ``EnvironmentWriter``。'''

    def __init__(self, access: AccessApp) -> None:
        self._access = access

    def upsert_environment(
        self,
        actor_id: str,
        project_id: str,
        *,
        env_id: str | None = None,
        name: str | None = None,
        target_version: str | None = None,
        base_url: str | None = None,
        allow_trial: bool | None = None,
        is_default: bool | None = None,
        variables: Mapping[str, Any] | None = None,
        hooks: Mapping[str, Any] | None = None,
        auth_profiles: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized_id = _normalized_env_id(env_id)
        existing = None
        if normalized_id is not None:
            listed = self._list_environments(project_id)
            for environment in listed.environments:
                if environment.id == normalized_id:
                    existing = _environment_dict(environment)
                    break
        updating = existing is not None
        payload = _clean_environment_payload(
            updating=updating,
            env_id=normalized_id,
            existing=existing,
            name=name,
            target_version=target_version,
            base_url=base_url,
            allow_trial=allow_trial,
            is_default=is_default,
            variables=variables,
            hooks=hooks,
            auth_profiles=auth_profiles,
        )
        if updating:
            assert normalized_id is not None
            view = self._update(
                actor_id,
                project_id,
                normalized_id,
                payload,
            )
        else:
            view = self._add(actor_id, project_id, payload)
        result = _environment_dict(view)
        result['unconfigured_secrets'] = _unconfigured_secrets(result)
        return result

    def _list_environments(self, project_id: str):
        try:
            return self._access.list_project_environments(
                ListProjectEnvironments(project_id=project_id)
            )
        except AccessError as exc:
            raise _tool_failure(exc) from exc

    def _add(
        self, actor_id: str, project_id: str, payload: Mapping[str, Any]
    ):
        try:
            return self._access.add_project_environment(
                AddProjectEnvironment(
                    actor_id=actor_id,
                    project_id=project_id,
                    environment=dict(payload),
                )
            )
        except AccessError as exc:
            raise _tool_failure(exc) from exc

    def _update(
        self,
        actor_id: str,
        project_id: str,
        env_id: str,
        payload: Mapping[str, Any],
    ):
        try:
            return self._access.update_project_environment(
                UpdateProjectEnvironment(
                    actor_id=actor_id,
                    project_id=project_id,
                    env_id=env_id,
                    environment=dict(payload),
                )
            )
        except AccessError as exc:
            raise _tool_failure(exc) from exc


# ---------------------------------------------------------------------------
# 入参清洗
# ---------------------------------------------------------------------------
def _clean_environment_payload(
    *,
    updating: bool,
    env_id: str | None,
    existing: Mapping[str, Any] | None,
    name: str | None,
    target_version: str | None,
    base_url: str | None,
    allow_trial: bool | None,
    is_default: bool | None,
    variables: Mapping[str, Any] | None,
    hooks: Mapping[str, Any] | None,
    auth_profiles: Mapping[str, Any] | None,
) -> dict[str, Any]:
    old = existing if isinstance(existing, Mapping) else {}
    payload: dict[str, Any] = {}
    if env_id is not None:
        payload['id'] = env_id
    for field, value in (
        ('name', name),
        ('target_version', target_version),
        ('base_url', base_url),
        ('allow_trial', allow_trial),
        ('is_default', is_default),
    ):
        if value is not None:
            payload[field] = value
    if variables is not None:
        if not isinstance(variables, Mapping):
            raise ToolFailure(
                'INVALID_ARGUMENT', 'variables must be a JSON object'
            )
        payload['variables'] = _clean_secret_map(
            variables,
            updating=updating,
            existing=old.get('variables'),
        )
    if hooks is not None:
        if not isinstance(hooks, Mapping):
            raise ToolFailure(
                'INVALID_ARGUMENT', 'hooks must be a JSON object'
            )
        payload['hooks'] = _clean_hooks(
            hooks,
            updating=updating,
            existing=old.get('hooks'),
        )
    if auth_profiles is not None:
        if not isinstance(auth_profiles, Mapping):
            raise ToolFailure(
                'INVALID_ARGUMENT', 'auth_profiles must be a JSON object'
            )
        payload['auth_profiles'] = _clean_auth_profiles(
            auth_profiles,
            updating=updating,
            existing=old.get('auth_profiles'),
        )
    return payload


def _clean_secret_map(
    incoming: Mapping[str, Any],
    *,
    updating: bool,
    existing: object,
) -> dict[str, Any]:
    old = existing if isinstance(existing, Mapping) else {}
    cleaned: dict[str, Any] = {}
    for key, value in incoming.items():
        if isinstance(key, str) and is_sensitive_name(key):
            cleaned[key] = _sensitive_value(
                updating=updating,
                has_old=key in old,
            )
        else:
            cleaned[key] = _clone_json(value)
    if updating:
        for key in old:
            if (
                isinstance(key, str)
                and is_sensitive_name(key)
                and key not in cleaned
            ):
                cleaned[key] = None
    return cleaned


def _clean_hooks(
    incoming: Mapping[str, Any],
    *,
    updating: bool,
    existing: object,
) -> dict[str, Any]:
    old_hooks = existing if isinstance(existing, Mapping) else {}
    cleaned: dict[str, Any] = {}
    for hook_name, raw_spec in incoming.items():
        if not isinstance(raw_spec, Mapping):
            cleaned[hook_name] = _clone_json(raw_spec)
            continue
        spec = {
            key: _clone_json(value)
            for key, value in raw_spec.items()
            if key != 'headers'
        }
        old_spec = old_hooks.get(hook_name)
        old_headers = (
            old_spec.get('headers') if isinstance(old_spec, Mapping) else None
        )
        if 'headers' in raw_spec:
            headers = raw_spec.get('headers')
            if headers is None:
                headers = {}
            if not isinstance(headers, Mapping):
                raise ToolFailure(
                    'INVALID_ARGUMENT',
                    f'hooks.{hook_name}.headers must be a JSON object',
                )
            spec['headers'] = _clean_secret_map(
                headers,
                updating=updating,
                existing=old_headers if updating else None,
            )
        elif updating and isinstance(old_headers, Mapping) and old_headers:
            spec['headers'] = _preserve_old_value(old_headers)
        cleaned[hook_name] = spec
    return cleaned


def _clean_auth_profiles(
    incoming: Mapping[str, Any],
    *,
    updating: bool,
    existing: object,
) -> dict[str, Any]:
    old_profiles = existing if isinstance(existing, Mapping) else {}
    cleaned: dict[str, Any] = {}
    for role, raw_profile in incoming.items():
        if not isinstance(raw_profile, Mapping):
            raise ToolFailure(
                'INVALID_ARGUMENT',
                f'auth_profiles.{role} must be a JSON object',
            )
        old_profile = old_profiles.get(role)
        cleaned[role] = _clean_auth_profile(
            raw_profile,
            updating=updating,
            old_profile=old_profile
            if isinstance(old_profile, Mapping)
            else None,
        )
    return cleaned


def _clean_auth_profile(
    incoming: Mapping[str, Any],
    *,
    updating: bool,
    old_profile: Mapping[str, Any] | None,
) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in incoming.items():
        if key == 'token':
            continue
        if key == 'headers' or key == 'register_headers':
            if value is None:
                value = {}
            if not isinstance(value, Mapping):
                raise ToolFailure(
                    'INVALID_ARGUMENT',
                    f'auth profile {key} must be a JSON object',
                )
            old_headers = (
                old_profile.get(key) if old_profile is not None else None
            )
            cleaned[key] = _clean_secret_map(
                value,
                updating=updating,
                existing=old_headers if updating else None,
            )
        elif key == 'body' or key == 'register_body':
            if value is None:
                value = {}
            if not isinstance(value, Mapping):
                raise ToolFailure(
                    'INVALID_ARGUMENT',
                    f'auth profile {key} must be a JSON object',
                )
            old_body = (
                old_profile.get(key) if old_profile is not None else None
            )
            cleaned[key] = _clean_body_value(
                value,
                updating=updating,
                existing=old_body if updating else None,
            )
        else:
            cleaned[key] = _clone_json(value)
    # Token 永远不接收 Agent 传入值：更新保留旧值，新建/原缺失落空串骨架。
    cleaned['token'] = None if updating else ''
    if updating and old_profile is not None:
        for map_key in ('headers', 'register_headers', 'body', 'register_body'):
            if map_key not in incoming:
                old_val = old_profile.get(map_key)
                if isinstance(old_val, Mapping) and old_val:
                    cleaned[map_key] = _preserve_old_value(old_val)
    return cleaned


def _clean_body_value(
    incoming: object,
    *,
    updating: bool,
    existing: object,
) -> object:
    if isinstance(incoming, Mapping):
        old = existing if isinstance(existing, Mapping) else {}
        cleaned: dict[str, Any] = {}
        for key, value in incoming.items():
            if isinstance(key, str) and is_sensitive_name(key):
                cleaned[key] = _sensitive_value(
                    updating=updating,
                    has_old=key in old,
                )
            elif isinstance(value, (Mapping, list, tuple)):
                cleaned[key] = _clean_body_value(
                    value,
                    updating=updating,
                    existing=old.get(key),
                )
            else:
                cleaned[key] = _clone_json(value)
        if updating:
            for key, value in old.items():
                if key in cleaned:
                    continue
                if isinstance(key, str) and is_sensitive_name(key):
                    cleaned[key] = None
                elif isinstance(value, Mapping):
                    nested = _old_sensitive_map(value)
                    if nested:
                        cleaned[key] = nested
        return cleaned
    if isinstance(incoming, (list, tuple)):
        old_list = existing if isinstance(existing, (list, tuple)) else ()
        return [
            _clean_body_value(
                item,
                updating=updating,
                existing=old_list[index]
                if index < len(old_list)
                else None,
            )
            if isinstance(item, (Mapping, list, tuple))
            else _clone_json(item)
            for index, item in enumerate(incoming)
        ]
    return _clone_json(incoming)


def _sensitive_value(*, updating: bool, has_old: bool) -> str | None:
    if not updating:
        return ''
    # 旧配置已有该敏感位置时交给 merge_secrets 保留旧密文；原本不存在则写入
    # 空串骨架，提示用户后续补填。
    return None if has_old else ''


def _old_sensitive_map(value: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(key, str) and is_sensitive_name(key):
            result[key] = None
        elif isinstance(item, Mapping):
            nested = _old_sensitive_map(item)
            if nested:
                result[key] = nested
    return result


def _preserve_old_value(value: object) -> object:
    if _is_masked_marker(value):
        return None
    if isinstance(value, Mapping):
        return {key: _preserve_old_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_preserve_old_value(item) for item in value]
    return _clone_json(value)


def _clone_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _clone_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clone_json(item) for item in value]
    return value


def _is_masked_marker(value: object) -> bool:
    return (
        isinstance(value, Mapping)
        and value.get('value') is None
        and ('is_set' in value or 'hint' in value)
    )


# ---------------------------------------------------------------------------
# 返回视图与待补填凭据扫描
# ---------------------------------------------------------------------------
def _environment_dict(environment: Any) -> dict[str, Any]:
    return {
        'id': environment.id,
        'name': environment.name,
        'target_version': environment.target_version,
        'base_url': environment.base_url,
        'allow_trial': environment.allow_trial,
        'variables': dict(environment.variables),
        'hooks': dict(environment.hooks),
        'auth_profiles': dict(environment.auth_profiles),
    }


def _unconfigured_secrets(environment: Mapping[str, Any]) -> list[str]:
    paths: list[str] = []
    variables = environment.get('variables')
    if isinstance(variables, Mapping):
        for key, value in variables.items():
            if (
                isinstance(key, str)
                and is_sensitive_name(key)
                and _is_unset_marker(value)
            ):
                paths.append(f'variables.{key}')
    hooks = environment.get('hooks')
    if isinstance(hooks, Mapping):
        for hook_name in ('before_run', 'after_run'):
            spec = hooks.get(hook_name)
            if not isinstance(spec, Mapping):
                continue
            headers = spec.get('headers')
            if not isinstance(headers, Mapping):
                continue
            for key, value in headers.items():
                if (
                    isinstance(key, str)
                    and is_sensitive_name(key)
                    and _is_unset_marker(value)
                ):
                    paths.append(f'hooks.{hook_name}.headers.{key}')
    profiles = environment.get('auth_profiles')
    if isinstance(profiles, Mapping):
        for role, profile in profiles.items():
            if not isinstance(role, str) or not isinstance(profile, Mapping):
                continue
            kind = profile.get('kind')
            if kind in ('bearer', 'api_key') and _is_unset_marker(
                profile.get('token')
            ):
                paths.append(f'auth_profiles.{role}.token')
            for headers_field in ('headers', 'register_headers'):
                headers = profile.get(headers_field)
                if isinstance(headers, Mapping):
                    for key, value in headers.items():
                        if (
                            isinstance(key, str)
                            and is_sensitive_name(key)
                            and _is_unset_marker(value)
                        ):
                            paths.append(
                                f'auth_profiles.{role}.{headers_field}.{key}'
                            )
            for body_field in ('body', 'register_body'):
                body = profile.get(body_field)
                if isinstance(body, Mapping):
                    _collect_body_unset(
                        body, f'auth_profiles.{role}.{body_field}', paths
                    )
    return paths


def _collect_body_unset(
    value: Mapping[str, Any], prefix: str, paths: list[str]
) -> None:
    for key, item in value.items():
        if not isinstance(key, str):
            continue
        path = f'{prefix}.{key}'
        if is_sensitive_name(key):
            if _is_unset_marker(item):
                paths.append(path)
            elif isinstance(item, Mapping):
                _collect_body_unset(item, path, paths)
            elif isinstance(item, list):
                _collect_body_list_unset(item, path, paths)
            continue
        if isinstance(item, Mapping):
            _collect_body_unset(item, path, paths)
        elif isinstance(item, list):
            _collect_body_list_unset(item, path, paths)


def _collect_body_list_unset(
    value: list, prefix: str, paths: list[str]
) -> None:
    for index, item in enumerate(value):
        path = f'{prefix}[{index}]'
        if isinstance(item, Mapping):
            _collect_body_unset(item, path, paths)
        elif isinstance(item, list):
            _collect_body_list_unset(item, path, paths)


def _is_unset_marker(value: object) -> bool:
    return (
        isinstance(value, Mapping)
        and value.get('value') is None
        and value.get('is_set') is False
    )


def _normalized_env_id(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolFailure(
            'INVALID_ARGUMENT', 'env_id must be a string or null'
        )
    text = value.strip()
    return text or None


def _tool_failure(error: AccessError) -> ToolFailure:
    return ToolFailure(error.code, error.message)
