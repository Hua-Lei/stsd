"""需要人工审批的写工具：声明、执行与参数预校验。"""

from __future__ import annotations

import inspect
import re
from collections.abc import Mapping
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.shared.implementation import (
    PYTEST_BASE_URL,
    PYTEST_KIND,
    InvalidImplementation,
    package_from_files,
    parse_implementation,
)

from .common import (
    _NULLABLE_STRING,
    ToolArgumentError,
    ToolContext,
    ToolSpec,
    _implementation_schema,
    _optional_text,
    _parameters,
    _required_positive_int,
    _required_text,
    _requirements_schema,
    _spec_schema,
)


def tool_specs() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name='create_section',
            description=(
                '在用例树中创建目录。该调用需要人工审批后才会真正写入。'
            ),
            parameters_schema=_parameters(
                {
                    'parent_id': _NULLABLE_STRING,
                    'name': {'type': 'string'},
                },
                ('name',),
            ),
            requires_approval=True,
            execute=_create_section,
        ),
        ToolSpec(
            name='add_testpoint',
            description=(
                '在目录下新建测试点并产生第一条草稿修订。建议填写 requirements '
                '需求关联与 spec 结构化要素（场景分类、目标接口、前置条件、'
                '请求参数、期望与判据、清理）。该调用需要人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'section_id': {'type': 'string'},
                    'proj_ver': {'type': 'string'},
                    'name': {'type': 'string'},
                    'description': {'type': 'string'},
                    'requirements': _requirements_schema(),
                    'spec': _spec_schema(),
                },
                ('section_id', 'proj_ver', 'name'),
            ),
            requires_approval=True,
            execute=_add_testpoint,
        ),
        ToolSpec(
            name='revise_testpoint',
            description=(
                '为既有测试点产生一条新修订；可同时更新 requirements 需求关联与 '
                'spec 结构化要素。该调用需要人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'proj_ver': {'type': 'string'},
                    'name': {'type': 'string'},
                    'description': {'type': 'string'},
                    'requirements': _requirements_schema(),
                    'spec': _spec_schema(),
                },
                ('testpoint_id', 'proj_ver', 'name'),
            ),
            requires_approval=True,
            execute=_revise_testpoint,
        ),
        ToolSpec(
            name='set_implementation',
            description=(
                '为草稿修订整包设置实现。kind 支持 pytest（缺省，接口功能测试）'
                '与 k6（性能/压力测试），inputs 缺省 ["base_url"]，source 会按 '
                'files 自动生成内容哈希；该调用需要人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'revision_ver': {'type': 'integer'},
                    'implementation': _implementation_schema(),
                    'files': {
                        'type': 'object',
                        'description': '包内相对路径到文件内容的映射',
                        'additionalProperties': {'type': 'string'},
                    },
                },
                (
                    'testpoint_id',
                    'revision_ver',
                    'implementation',
                    'files',
                ),
            ),
            requires_approval=True,
            execute=_set_implementation,
        ),
        ToolSpec(
            name='create_task',
            description=(
                '在当前项目的指定版本下创建一个草稿任务。该调用需要人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {
                        'type': 'string',
                        'description': '项目版本号，例如 "v1.0"。',
                    },
                    'title': {
                        'type': ['string', 'null'],
                        'description': '任务标题；省略时由前端显示为未命名。',
                    },
                },
                ('proj_ver',),
            ),
            requires_approval=True,
            execute=_create_task,
        ),
        ToolSpec(
            name='add_task_items',
            description=(
                '把测试点以指定的已冻结修订加入草稿任务。items 的每一项都必须'
                '给出 testpoint_id 和 revision_ver（修订钉选）。该调用需要'
                '人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'task_id': {'type': 'string'},
                    'items': {
                        'type': 'array',
                        'minItems': 1,
                        'items': {
                            'type': 'object',
                            'properties': {
                                'testpoint_id': {'type': 'string'},
                                'revision_ver': {
                                    'type': 'integer',
                                    'minimum': 1,
                                },
                            },
                            'required': ['testpoint_id', 'revision_ver'],
                            'additionalProperties': False,
                        },
                    },
                },
                ('task_id', 'items'),
            ),
            requires_approval=True,
            execute=_add_task_items,
        ),
        ToolSpec(
            name='upsert_project_environment',
            description=(
                '新增或更新项目环境结构配置（含 variables、hooks 与 '
                'auth_profiles 鉴权骨架）。env_id 已存在时更新该环境，'
                '不存在或省略时新建；该调用需要人工审批。所有密码、Token、'
                'API Key 与敏感请求头字段会被平台自动剥离：更新已有环境时'
                '保留旧密文，新建或原缺失时置空待补填；无需也不应传入真实凭据。'
                '审批通过后返回脱敏后的环境视图与 unconfigured_secrets'
                '（尚待用户补填的凭据路径），请提醒用户前往环境配置界面补填。'
            ),
            parameters_schema=_parameters(
                {
                    'env_id': {
                        'type': ['string', 'null'],
                        'description': (
                            '已存在环境的 id 时更新该环境；省略或传 null '
                            '时新建环境，也可传入新环境 id。'
                        ),
                    },
                    'name': {
                        'type': ['string', 'null'],
                        'description': '环境名称。',
                    },
                    'target_version': {
                        'type': ['string', 'null'],
                        'description': '被测目标版本标签。',
                    },
                    'base_url': {
                        'type': ['string', 'null'],
                        'description': '环境地址，例如 https://example.com。',
                    },
                    'allow_trial': {
                        'type': ['boolean', 'null'],
                        'description': '是否允许草稿试跑。',
                    },
                    'is_default': {
                        'type': ['boolean', 'null'],
                        'description': '是否设为项目默认环境。',
                    },
                    'variables': {
                        'type': ['object', 'null'],
                        'description': (
                            '环境变量映射；敏感名称的值会被自动剥离或保留旧值。'
                        ),
                    },
                    'hooks': {
                        'type': ['object', 'null'],
                        'description': (
                            'before_run / after_run 钩子配置；敏感请求头会被'
                            '自动剥离或保留旧值。'
                        ),
                    },
                    'auth_profiles': {
                        'type': ['object', 'null'],
                        'description': (
                            '按角色名组织的鉴权配置骨架；token、敏感请求头与'
                            '敏感请求体字段会被自动剥离或保留旧值。'
                        ),
                        'additionalProperties': {'type': 'object'},
                    },
                },
            ),
            requires_approval=True,
            execute=_upsert_project_environment,
        ),
        ToolSpec(
            name='update_version_scope',
            description=(
                '更新指定项目版本的本轮测试范围（summary、in_scope）与排除项'
                '（exclusions）。先调用 get_version_scope 与文档工具确认现有'
                '范围和文档变化后再提交；该调用需要人工审批后才会生效。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {
                        'type': 'string',
                        'description': '项目版本号，例如 "v1.0"。',
                    },
                    'summary': {
                        'type': ['string', 'null'],
                        'description': '本轮测试范围概述。',
                    },
                    'in_scope': {
                        'type': 'array',
                        'description': '纳入本轮范围的需求、接口或其他条目。',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'kind': {
                                    'type': 'string',
                                    'enum': ['requirement', 'endpoint', 'other'],
                                },
                                'ref': {'type': 'string'},
                                'title': {'type': 'string'},
                                'note': {'type': 'string'},
                            },
                            'required': ['kind', 'ref'],
                            'additionalProperties': False,
                        },
                    },
                    'exclusions': {
                        'type': 'array',
                        'description': '本轮明确排除的目标及原因。',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'target': {'type': 'string'},
                                'reason': {'type': 'string'},
                            },
                            'required': ['target'],
                            'additionalProperties': False,
                        },
                    },
                },
                ('proj_ver',),
            ),
            requires_approval=True,
            execute=_update_version_scope,
        ),
    )


def _create_section(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    return context.writer.create_section(
        context.actor_id,
        context.project_id,
        payload.get('parent_id'),
        payload['name'],
    )


def _accepts_kwarg(func: Any, name: str) -> bool:
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == name:
            return True
    return False


def _add_testpoint(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    kwargs: dict[str, Any] = {}
    if payload.get('requirements'):
        kwargs['requirements'] = payload['requirements']
    if payload.get('spec') is not None:
        kwargs['spec'] = payload['spec']
    if context.operation_provenance is not None and _accepts_kwarg(
        context.writer.add_testpoint, 'provenance'
    ):
        kwargs['provenance'] = dict(context.operation_provenance)
    return context.writer.add_testpoint(
        context.actor_id,
        context.project_id,
        payload['section_id'],
        payload['name'],
        payload['proj_ver'],
        payload.get('description', ''),
        **kwargs,
    )


def _revise_testpoint(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    kwargs: dict[str, Any] = {}
    if payload.get('requirements'):
        kwargs['requirements'] = payload['requirements']
    if payload.get('spec') is not None:
        kwargs['spec'] = payload['spec']
    if context.operation_provenance is not None and _accepts_kwarg(
        context.writer.revise_testpoint, 'provenance'
    ):
        kwargs['provenance'] = dict(context.operation_provenance)
    return context.writer.revise_testpoint(
        context.actor_id,
        payload['testpoint_id'],
        payload['proj_ver'],
        payload['name'],
        payload.get('description', ''),
        **kwargs,
    )


def _set_implementation(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    kwargs: dict[str, Any] = {}
    if context.operation_provenance is not None and _accepts_kwarg(
        context.writer.set_implementation, 'provenance'
    ):
        kwargs['provenance'] = dict(context.operation_provenance)
    return context.writer.set_implementation(
        context.actor_id,
        payload['testpoint_id'],
        payload['revision_ver'],
        payload['implementation'],
        payload['files'],
        **kwargs,
    )


def _create_task(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    return context.tasks.create_task(
        context.project_id,
        payload['proj_ver'],
        payload.get('title'),
    )


def _add_task_items(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    return context.tasks.add_items(
        context.project_id,
        payload['task_id'],
        payload['pins'],
    )


def _upsert_project_environment(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    writer = context.environment_writer
    if writer is None:
        raise ToolFailure(
            'TOOL_UNAVAILABLE',
            'upsert_project_environment is not available in this session',
        )
    env_id = payload.get('env_id')
    allowed = {
        'name',
        'target_version',
        'base_url',
        'allow_trial',
        'is_default',
        'variables',
        'hooks',
        'auth_profiles',
    }
    kwargs = {
        key: value
        for key, value in payload.items()
        if key in allowed
    }
    return writer.upsert_environment(
        context.actor_id,
        context.project_id,
        env_id=env_id if isinstance(env_id, str) else None,
        **kwargs,
    )


def _update_version_scope(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    writer = context.scope_writer
    if writer is None:
        raise ToolFailure(
            'TOOL_UNAVAILABLE',
            'update_version_scope is not available in this session',
        )
    return writer.update_version_scope(
        context.actor_id,
        context.project_id,
        payload['proj_ver'],
        summary=payload.get('summary', ''),
        in_scope=payload.get('in_scope', ()),
        exclusions=payload.get('exclusions', ()),
    )


def prepare_write_arguments(
    name: str, arguments: Mapping[str, Any]
) -> dict[str, Any]:
    '''把已解析的写工具参数校验并规范化为 ``Operation.payload``。'''

    if name == 'create_section':
        return {
            'parent_id': _optional_text(arguments, 'parent_id'),
            'name': _required_text(arguments, 'name'),
        }
    if name == 'add_testpoint':
        payload: dict[str, Any] = {
            'section_id': _required_text(arguments, 'section_id'),
            'proj_ver': _required_text(arguments, 'proj_ver'),
            'name': _required_text(arguments, 'name'),
            'description': _optional_text(arguments, 'description') or '',
        }
        requirements = _prepare_requirements(arguments)
        if requirements:
            payload['requirements'] = requirements
        spec = _prepare_spec(arguments)
        if spec is not None:
            payload['spec'] = spec
        return payload
    if name == 'revise_testpoint':
        payload = {
            'testpoint_id': _required_text(arguments, 'testpoint_id'),
            'proj_ver': _required_text(arguments, 'proj_ver'),
            'name': _required_text(arguments, 'name'),
            'description': _optional_text(arguments, 'description') or '',
        }
        requirements = _prepare_requirements(arguments)
        if requirements:
            payload['requirements'] = requirements
        spec = _prepare_spec(arguments)
        if spec is not None:
            payload['spec'] = spec
        return payload
    if name == 'set_implementation':
        return _prepare_set_implementation(arguments)
    if name == 'create_task':
        return {
            'proj_ver': _required_text(arguments, 'proj_ver'),
            'title': _optional_text(arguments, 'title'),
        }
    if name == 'add_task_items':
        return {
            'task_id': _required_text(arguments, 'task_id'),
            'pins': _prepare_task_pins(arguments),
        }
    if name == 'upsert_project_environment':
        return _prepare_upsert_environment(arguments)
    if name == 'update_version_scope':
        return _prepare_update_version_scope(arguments)
    raise ToolArgumentError(f'unknown write tool {name!r}')


def _prepare_upsert_environment(
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    env_id = arguments.get('env_id')
    if env_id is not None:
        if not isinstance(env_id, str):
            raise ToolArgumentError('env_id must be a string or null')
        text = env_id.strip()
        if text:
            payload['env_id'] = text
    for field in ('name', 'target_version', 'base_url'):
        value = arguments.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ToolArgumentError(
                f'{field} must be a string or null'
            )
        payload[field] = value.strip()
    for field in ('allow_trial', 'is_default'):
        value = arguments.get(field)
        if value is None:
            continue
        if not isinstance(value, bool):
            raise ToolArgumentError(
                f'{field} must be a boolean or null'
            )
        payload[field] = value
    for field in ('variables', 'hooks', 'auth_profiles'):
        value = arguments.get(field)
        if value is None:
            continue
        if not isinstance(value, Mapping):
            raise ToolArgumentError(
                f'{field} must be a JSON object or null'
            )
        payload[field] = _prepare_environment_mapping(field, value)
    return payload


def _prepare_environment_mapping(
    field: str, value: Mapping[str, Any]
) -> dict[str, Any]:
    prepared = dict(value)
    if field == 'auth_profiles':
        for role, profile in prepared.items():
            if not isinstance(role, str) or not role.strip():
                raise ToolArgumentError(
                    'auth_profiles role names must be non-empty strings'
                )
            if not isinstance(profile, Mapping):
                raise ToolArgumentError(
                    f'auth_profiles.{role} must be a JSON object'
                )
    return prepared


_TOOL_SENSITIVE_HEADERS = frozenset(
    {
        'authorization',
        'cookie',
        'set-cookie',
        'x-api-key',
        'proxy-authorization',
    }
)
_TOOL_SENSITIVE_PARTS = (
    'token',
    'secret',
    'password',
    'passwd',
    'credential',
    'authorization',
    'cookie',
)


def _tool_is_sensitive_name(name: str) -> bool:
    '''与 shared.env_config 的敏感名称规则保持一致。

    ``tools`` 包属于纯逻辑模块，不能跨层 import 环境配置模块；这里只做
    审批前载荷脱敏，最终写入仍由集成适配器按同一规则强制清洗。
    '''

    lowered = name.strip().lower()
    if lowered in _TOOL_SENSITIVE_HEADERS:
        return True
    if any(part in lowered for part in _TOOL_SENSITIVE_PARTS):
        return True
    segments = [
        part for part in re.split(r'[^a-z0-9]+', lowered) if part
    ]
    return 'key' in segments or 'apikey' in segments


def _is_masked_marker(value: object) -> bool:
    return (
        isinstance(value, Mapping)
        and value.get('value') is None
        and ('is_set' in value or 'hint' in value)
    )


def _strip_secret_value(value: object) -> object:
    if isinstance(value, str):
        return None if value else value
    if _is_masked_marker(value):
        return dict(value)  # type: ignore[arg-type]
    return None


def _sanitize_secret_map(value: Mapping[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(key, str) and _tool_is_sensitive_name(key):
            cleaned[key] = _strip_secret_value(item)
        else:
            cleaned[key] = item
    return cleaned


def _sanitize_body(value: object) -> object:
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(key, str) and _tool_is_sensitive_name(key):
                cleaned[key] = _strip_secret_value(item)
            else:
                cleaned[key] = _sanitize_body(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize_body(item) for item in value]
    return value


def _sanitize_hooks(value: Mapping[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for hook_name, raw_spec in value.items():
        if not isinstance(raw_spec, Mapping):
            cleaned[hook_name] = raw_spec
            continue
        spec: dict[str, Any] = {}
        for key, item in raw_spec.items():
            if key == 'headers' and isinstance(item, Mapping):
                spec[key] = _sanitize_secret_map(item)
            else:
                spec[key] = item
        cleaned[hook_name] = spec
    return cleaned


def _sanitize_auth_profiles(
    value: Mapping[str, Any],
) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for role, raw_profile in value.items():
        if not isinstance(raw_profile, Mapping):
            cleaned[role] = raw_profile
            continue
        profile: dict[str, Any] = {}
        for key, item in raw_profile.items():
            if key == 'token':
                profile[key] = _strip_secret_value(item)
            elif (
                key in ('headers', 'register_headers')
                and isinstance(item, Mapping)
            ):
                profile[key] = _sanitize_secret_map(item)
            elif key in ('body', 'register_body'):
                profile[key] = _sanitize_body(item)
            else:
                profile[key] = item
        cleaned[role] = profile
    return cleaned


def sanitize_environment_write_payload(
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    '''剥离审批操作载荷中的明文凭据，避免进入待审批记录与回放。'''

    cleaned = dict(payload)
    if isinstance(cleaned.get('variables'), Mapping):
        cleaned['variables'] = _sanitize_secret_map(
            cleaned['variables']  # type: ignore[arg-type]
        )
    if isinstance(cleaned.get('hooks'), Mapping):
        cleaned['hooks'] = _sanitize_hooks(
            cleaned['hooks']  # type: ignore[arg-type]
        )
    if isinstance(cleaned.get('auth_profiles'), Mapping):
        cleaned['auth_profiles'] = _sanitize_auth_profiles(
            cleaned['auth_profiles']  # type: ignore[arg-type]
        )
    return cleaned


def _prepare_set_implementation(
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    testpoint_id = _required_text(arguments, 'testpoint_id')
    revision_ver = _required_positive_int(arguments, 'revision_ver')
    files = _read_files(arguments)
    try:
        delivered = package_from_files(files)
    except InvalidImplementation as exc:
        raise ToolArgumentError(f'files are invalid: {exc}') from exc

    raw_implementation = arguments.get('implementation')
    if not isinstance(raw_implementation, Mapping):
        raise ToolArgumentError('implementation must be a JSON object')
    declaration = dict(raw_implementation)
    declaration.setdefault('kind', PYTEST_KIND)
    declaration.setdefault('inputs', [PYTEST_BASE_URL])
    if not declaration.get('source'):
        declaration['source'] = delivered.to_dict()
    try:
        implementation = parse_implementation(declaration)
    except InvalidImplementation as exc:
        raise ToolArgumentError(
            f'implementation is invalid: {exc}'
        ) from exc
    if implementation.source != delivered:
        raise ToolArgumentError(
            'files must exactly match implementation.source'
        )
    return {
        'testpoint_id': testpoint_id,
        'revision_ver': revision_ver,
        'implementation': implementation.to_dict(),
        'files': files,
    }


def _read_files(arguments: Mapping[str, Any]) -> dict[str, str]:
    raw_files = arguments.get('files')
    if not isinstance(raw_files, Mapping):
        raise ToolArgumentError('files must be a JSON object')
    files: dict[str, str] = {}
    for path, content in raw_files.items():
        if not isinstance(path, str) or not isinstance(content, str):
            raise ToolArgumentError(
                'files must map relative paths to file contents'
            )
        files[path] = content
    return files


def _prepare_task_pins(
    arguments: Mapping[str, Any],
) -> dict[str, int]:
    raw_items = arguments.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        raise ToolArgumentError('items must be a non-empty array')
    pins: dict[str, int] = {}
    for index, item in enumerate(raw_items):
        if not isinstance(item, Mapping):
            raise ToolArgumentError(f'items[{index}] must be an object')
        testpoint_id = item.get('testpoint_id')
        revision_ver = item.get('revision_ver')
        if not isinstance(testpoint_id, str) or not testpoint_id.strip():
            raise ToolArgumentError(
                f'items[{index}].testpoint_id must be a non-empty string'
            )
        if (
            isinstance(revision_ver, bool)
            or not isinstance(revision_ver, int)
            or revision_ver < 1
        ):
            raise ToolArgumentError(
                f'items[{index}].revision_ver must be a positive integer'
            )
        testpoint_id = testpoint_id.strip()
        if testpoint_id in pins:
            raise ToolArgumentError(
                f'items contains duplicate testpoint_id {testpoint_id!r}'
            )
        pins[testpoint_id] = revision_ver
    return pins


_SPEC_CATEGORIES = frozenset(
    {'normal', 'boundary', 'permission', 'exception', 'other'}
)
_SPEC_PRIORITIES = frozenset({'P0', 'P1', 'P2', 'P3'})


def _prepare_requirements(
    arguments: Mapping[str, Any],
) -> list[dict[str, Any]]:
    raw = arguments.get('requirements')
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ToolArgumentError('requirements must be an array')
    prepared: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None]] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ToolArgumentError(
                f'requirements[{index}] must be an object'
            )
        req_id = item.get('req_id')
        if not isinstance(req_id, str) or not req_id.strip():
            raise ToolArgumentError(
                f'requirements[{index}].req_id must be a non-empty string'
            )
        doc_id = item.get('doc_id')
        if doc_id is not None and not isinstance(doc_id, str):
            raise ToolArgumentError(
                f'requirements[{index}].doc_id must be a string or null'
            )
        clean_doc_id = doc_id.strip() if isinstance(doc_id, str) else None
        clean_doc_id = clean_doc_id or None
        title = item.get('title', '')
        excerpt = item.get('excerpt', '')
        if not isinstance(title, str) or not isinstance(excerpt, str):
            raise ToolArgumentError(
                f'requirements[{index}] title and excerpt must be strings'
            )
        clean_req_id = req_id.strip()
        key = (clean_req_id, clean_doc_id)
        if key in seen:
            continue
        seen.add(key)
        prepared.append(
            {
                'req_id': clean_req_id,
                'doc_id': clean_doc_id,
                'title': title.strip(),
                'excerpt': excerpt.strip(),
            }
        )
    return prepared


def _prepare_spec(arguments: Mapping[str, Any]) -> dict[str, Any] | None:
    raw = arguments.get('spec')
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ToolArgumentError('spec must be an object or null')
    category = raw.get('category')
    if isinstance(category, str):
        category = category.strip() or None
    if category is not None and (
        not isinstance(category, str) or category not in _SPEC_CATEGORIES
    ):
        raise ToolArgumentError(
            f'spec.category must be one of {sorted(_SPEC_CATEGORIES)}'
        )
    priority = raw.get('priority')
    if isinstance(priority, str):
        priority = priority.strip().upper() or None
    if priority is not None and (
        not isinstance(priority, str) or priority not in _SPEC_PRIORITIES
    ):
        raise ToolArgumentError(
            f'spec.priority must be one of {sorted(_SPEC_PRIORITIES)}'
        )
    fields: dict[str, Any] = {
        'category': category,
        'priority': priority,
    }
    for name in (
        'endpoint',
        'preconditions',
        'request_params',
        'expected',
        'cleanup',
    ):
        value = raw.get(name, '')
        if value is None:
            value = ''
        if not isinstance(value, str):
            raise ToolArgumentError(f'spec.{name} must be a string')
        fields[name] = value.strip()
    if (
        fields['category'] is None
        and fields['priority'] is None
        and not any(
            fields[name]
            for name in (
                'endpoint',
                'preconditions',
                'request_params',
                'expected',
                'cleanup',
            )
        )
    ):
        return None
    return fields


_SCOPE_ITEM_KINDS = frozenset({'requirement', 'endpoint', 'other'})


def _prepare_update_version_scope(
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    summary = _optional_text(arguments, 'summary') or ''
    raw_in_scope = arguments.get('in_scope')
    in_scope: list[dict[str, str]] = []
    if raw_in_scope is not None:
        if not isinstance(raw_in_scope, list):
            raise ToolArgumentError('in_scope must be an array')
        seen_scope: set[tuple[str, str]] = set()
        for index, item in enumerate(raw_in_scope):
            if not isinstance(item, Mapping):
                raise ToolArgumentError(f'in_scope[{index}] must be an object')
            kind = item.get('kind')
            if not isinstance(kind, str) or kind not in _SCOPE_ITEM_KINDS:
                raise ToolArgumentError(
                    f'in_scope[{index}].kind must be one of '
                    f'{sorted(_SCOPE_ITEM_KINDS)}'
                )
            ref = item.get('ref')
            if not isinstance(ref, str) or not ref.strip():
                raise ToolArgumentError(
                    f'in_scope[{index}].ref must be a non-empty string'
                )
            title = item.get('title', '')
            note = item.get('note', '')
            if not isinstance(title, str) or not isinstance(note, str):
                raise ToolArgumentError(
                    f'in_scope[{index}] title and note must be strings'
                )
            clean_ref = ref.strip()
            dedup_key = (kind, clean_ref.upper())
            if dedup_key in seen_scope:
                continue
            seen_scope.add(dedup_key)
            in_scope.append(
                {
                    'kind': kind,
                    'ref': clean_ref,
                    'title': title.strip(),
                    'note': note.strip(),
                }
            )
    raw_exclusions = arguments.get('exclusions')
    exclusions: list[dict[str, str]] = []
    if raw_exclusions is not None:
        if not isinstance(raw_exclusions, list):
            raise ToolArgumentError('exclusions must be an array')
        seen_excl: set[str] = set()
        for index, item in enumerate(raw_exclusions):
            if not isinstance(item, Mapping):
                raise ToolArgumentError(
                    f'exclusions[{index}] must be an object'
                )
            target = item.get('target')
            if not isinstance(target, str) or not target.strip():
                raise ToolArgumentError(
                    f'exclusions[{index}].target must be a non-empty string'
                )
            reason = item.get('reason', '')
            if not isinstance(reason, str):
                raise ToolArgumentError(
                    f'exclusions[{index}].reason must be a string'
                )
            clean_target = target.strip()
            dedup_key_excl = clean_target.upper()
            if dedup_key_excl in seen_excl:
                continue
            seen_excl.add(dedup_key_excl)
            exclusions.append(
                {
                    'target': clean_target,
                    'reason': reason.strip(),
                }
            )
    return {
        'proj_ver': proj_ver,
        'summary': summary,
        'in_scope': in_scope,
        'exclusions': exclusions,
    }
