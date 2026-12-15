'''项目 ``web_config`` 的多环境归一化、脱敏与合并规则。

项目配置保存在 Access 的 ``projects.web_config`` 这一 JSON 列里，统一为
多环境格式 ``{"environments": [...], "default_env_id": "..."}``，不再
支持旧的单条环境平铺格式。这里提供一组纯函数，让 Access（读写/脱敏）、
Task 规划（锁定快照）和执行器（运行绑定）共用同一套解释：

- 对外读模型里的敏感值统一替换为 ``{"value": None, "is_set": ..., "hint": ...}``；
- 写入时遇到脱敏标记或 ``None`` 表示“保留原值”。
'''

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

REDACTED = '***REDACTED***'

_SENSITIVE_HEADERS = frozenset(
    {
        'authorization',
        'cookie',
        'set-cookie',
        'x-api-key',
        'proxy-authorization',
    }
)
_SENSITIVE_PARTS = (
    'token',
    'secret',
    'password',
    'passwd',
    'credential',
    'authorization',
    'cookie',
)

_ENV_ID_PATTERN = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')


def is_sensitive_name(name: object) -> bool:
    '''按名称判断变量或请求头是否敏感。'''

    lowered = str(name).strip().lower()
    if lowered in _SENSITIVE_HEADERS:
        return True
    if any(part in lowered for part in _SENSITIVE_PARTS):
        return True
    segments = [s for s in re.split(r'[^a-z0-9]+', lowered) if s]
    return 'key' in segments or 'apikey' in segments


def masked_value(value: str) -> dict[str, Any]:
    '''把敏感值转换成对外脱敏形态。'''

    text = str(value)
    if not text:
        hint = ''
    elif len(text) > 4:
        hint = '****' + text[-4:]
    else:
        hint = '****'
    return {'value': None, 'is_set': bool(text), 'hint': hint}


def is_masked_value(value: object) -> bool:
    '''判断一个写入值是否表示“保留原值”的脱敏占位符。'''

    if isinstance(value, str):
        return value == REDACTED
    if isinstance(value, Mapping):
        return (
            value.get('value') is None
            and ('is_set' in value or 'hint' in value)
        )
    return False


def normalize_environment(
    raw: Mapping[str, Any] | None, *, fallback_id: str | None = None
) -> dict[str, Any] | None:
    '''把单条环境整理成统一形状；缺少合法 id 时返回 None。'''

    if not isinstance(raw, Mapping):
        return None
    raw_id = raw.get('id', fallback_id)
    if not isinstance(raw_id, str):
        return None
    env_id = raw_id.strip()
    if not env_id:
        return None

    name = raw.get('name')
    base_url = raw.get('base_url')
    target_version = raw.get('target_version')
    hooks = raw.get('hooks')
    variables = raw.get('variables')
    allow_trial = raw.get('allow_trial', True)

    clean_variables: dict[str, str] = {}
    if isinstance(variables, Mapping):
        for key, value in variables.items():
            if isinstance(key, str) and key and isinstance(value, str):
                clean_variables[key] = value

    return {
        'id': env_id,
        'name': name if isinstance(name, str) else '',
        'base_url': base_url if isinstance(base_url, str) else '',
        'target_version': (
            target_version if isinstance(target_version, str) else ''
        ),
        'variables': clean_variables,
        'hooks': copy.deepcopy(dict(hooks))
        if isinstance(hooks, Mapping) else {},
        'allow_trial': allow_trial if isinstance(allow_trial, bool) else True,
    }


def is_multi_environment_config(raw: object) -> bool:
    '''判断是否为多环境形状（必须带 ``environments`` 列表）。'''

    return isinstance(raw, Mapping) and isinstance(
        raw.get('environments'), list
    )


def normalize_web_config(raw: object) -> dict[str, Any]:
    '''把 ``web_config`` 归一化为多环境形状；非多环境形状视为空配置。'''

    mapping: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    environments = mapping.get('environments')
    if not isinstance(environments, list):
        return {'environments': [], 'default_env_id': ''}
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in environments:
        env = normalize_environment(item)
        if env is None or env['id'] in seen:
            continue
        seen.add(env['id'])
        normalized.append(env)
    default_id = mapping.get('default_env_id')
    if not isinstance(default_id, str) or default_id not in seen:
        default_id = normalized[0]['id'] if normalized else ''
    return {
        'environments': normalized,
        'default_env_id': default_id,
    }


def get_environment(
    normalized: Mapping[str, Any], env_id: str
) -> dict[str, Any] | None:
    '''按 id 精确查找环境；找不到返回 None。'''

    environments = normalized.get('environments')
    if not isinstance(environments, list):
        return None
    for env in environments:
        if isinstance(env, Mapping) and env.get('id') == env_id:
            return env  # type: ignore[return-value]
    return None


def default_environment(
    normalized: Mapping[str, Any],
) -> dict[str, Any] | None:
    '''取默认环境；默认 id 失效时回落到第一条。'''

    environments = normalized.get('environments')
    if not isinstance(environments, list) or not environments:
        return None
    default_id = normalized.get('default_env_id')
    for env in environments:
        if isinstance(env, Mapping) and env.get('id') == default_id:
            return env  # type: ignore[return-value]
    first = environments[0]
    return first if isinstance(first, Mapping) else None  # type: ignore


def resolve_environment(
    normalized: Mapping[str, Any], env_id: str | None = None
) -> dict[str, Any] | None:
    '''显式 id 精确查找；未指定时回落到默认环境。'''

    if env_id is not None:
        return get_environment(normalized, env_id)
    return default_environment(normalized)


def runtime_config(env: Mapping[str, Any]) -> dict[str, Any]:
    '''把一条环境展开成执行器/钩子解析器认识的原生 web_config 形状。'''

    variables = env.get('variables')
    resolved: dict[str, Any] = {}
    if isinstance(variables, Mapping):
        for key, value in variables.items():
            if isinstance(key, str) and isinstance(value, str):
                resolved[key] = value
    base_url = env.get('base_url')
    resolved['base_url'] = base_url if isinstance(base_url, str) else ''
    hooks = env.get('hooks')
    resolved['hooks'] = copy.deepcopy(dict(hooks)) if isinstance(hooks, Mapping) else {}
    return resolved


def _mask_hooks(hooks: object) -> dict[str, Any]:
    if not isinstance(hooks, Mapping):
        return {}
    masked: dict[str, Any] = copy.deepcopy(dict(hooks))
    for name, spec in list(masked.items()):
        if not isinstance(spec, Mapping):
            continue
        headers = spec.get('headers')
        if not isinstance(headers, Mapping):
            continue
        spec_copy = dict(spec)
        spec_copy['headers'] = {
            key: masked_value(value)
            if isinstance(value, str) and is_sensitive_name(key)
            else value
            for key, value in headers.items()
        }
        masked[name] = spec_copy
    return masked


def mask_environment(env: Mapping[str, Any]) -> dict[str, Any]:
    '''脱敏单条环境：敏感变量和敏感请求头不返回明文。'''

    masked = copy.deepcopy(dict(env))
    variables = env.get('variables')
    if isinstance(variables, Mapping):
        masked['variables'] = {
            key: masked_value(value)
            if isinstance(value, str) and is_sensitive_name(key)
            else value
            for key, value in variables.items()
        }
    masked['hooks'] = _mask_hooks(env.get('hooks'))
    return masked


def mask_web_config(raw: object) -> dict[str, Any]:
    '''脱敏完整的 ``web_config``（多环境形状）。'''

    normalized = normalize_web_config(raw)
    return {
        'environments': [
            mask_environment(env) for env in normalized['environments']
        ],
        'default_env_id': normalized['default_env_id'],
    }


def _merge_variables(
    old_values: Mapping[str, Any] | None,
    incoming: Mapping[str, Any],
) -> dict[str, str]:
    old = old_values if isinstance(old_values, Mapping) else {}
    merged: dict[str, str] = {}
    for key, value in incoming.items():
        if not isinstance(key, str) or not key:
            continue
        if value is None or is_masked_value(value):
            if isinstance(old.get(key), str):
                merged[key] = old[key]
        elif isinstance(value, str):
            merged[key] = value
    return merged


def _merge_hooks(old_hooks: object, incoming: Mapping[str, Any]) -> dict[str, Any]:
    old = old_hooks if isinstance(old_hooks, Mapping) else {}
    merged: dict[str, Any] = {}
    for name, spec in incoming.items():
        if not isinstance(spec, Mapping):
            continue
        spec_copy = copy.deepcopy(dict(spec))
        headers = spec.get('headers')
        if isinstance(headers, Mapping):
            old_spec = old.get(name) if isinstance(old, Mapping) else None
            old_headers = (
                old_spec.get('headers', {})
                if isinstance(old_spec, Mapping)
                else {}
            )
            if not isinstance(old_headers, Mapping):
                old_headers = {}
            merged_headers: dict[str, Any] = {}
            for key, value in headers.items():
                if not isinstance(key, str) or not key:
                    continue
                if value is None or is_masked_value(value):
                    if isinstance(old_headers.get(key), str):
                        merged_headers[key] = old_headers[key]
                elif isinstance(value, str):
                    merged_headers[key] = value
                else:
                    merged_headers[key] = copy.deepcopy(value)
            spec_copy['headers'] = merged_headers
        merged[name] = spec_copy
    return merged


def merge_environment(
    old_env: Mapping[str, Any] | None,
    incoming: Mapping[str, Any],
    *,
    env_id: str | None = None,
) -> dict[str, Any]:
    '''合并一条环境：敏感字段的 ``None``/脱敏标记表示保留旧值。'''

    old = old_env if isinstance(old_env, Mapping) else {}
    resolved_id = env_id or incoming.get('id') or old.get('id')
    name = incoming.get('name')
    base_url = incoming.get('base_url')
    target_version = incoming.get('target_version')
    allow_trial = incoming.get('allow_trial', True)
    incoming_variables = incoming.get('variables')
    incoming_hooks = incoming.get('hooks')

    variables = _merge_variables(
        old.get('variables'),
        incoming_variables if isinstance(incoming_variables, Mapping) else {},
    )
    hooks = _merge_hooks(
        old.get('hooks'),
        incoming_hooks if isinstance(incoming_hooks, Mapping) else {},
    )
    return {
        'id': str(resolved_id) if resolved_id is not None else '',
        'name': name if isinstance(name, str) else '',
        'base_url': base_url if isinstance(base_url, str) else '',
        'target_version': (
            target_version if isinstance(target_version, str) else ''
        ),
        'variables': variables,
        'hooks': hooks,
        'allow_trial': allow_trial if isinstance(allow_trial, bool) else True,
    }


def merge_masked_web_config(old_raw: object, new_raw: object) -> dict[str, Any]:
    '''写入前兜底合并：按环境 id 合并，绝不把脱敏占位符落盘。'''

    if not is_multi_environment_config(new_raw):
        return {'environments': [], 'default_env_id': ''}
    assert isinstance(new_raw, Mapping)
    old_normalized = normalize_web_config(old_raw)
    old_by_id = {env['id']: env for env in old_normalized['environments']}
    environments: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in new_raw['environments']:
        if not isinstance(item, Mapping):
            continue
        raw_id = item.get('id')
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        env_id = raw_id.strip()
        if env_id in seen:
            continue
        seen.add(env_id)
        environments.append(
            merge_environment(old_by_id.get(env_id), item, env_id=env_id)
        )
    default_id = new_raw.get('default_env_id')
    if not isinstance(default_id, str) or default_id not in seen:
        default_id = environments[0]['id'] if environments else ''
    return {
        'environments': environments,
        'default_env_id': default_id,
    }


def valid_env_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ENV_ID_PATTERN.match(value.strip()))
