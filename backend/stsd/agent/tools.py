'''自描述工具注册表。

每个工具统一声明为 ``ToolSpec(name, description, parameters_schema,
requires_approval, execute)``：

* ``requires_approval=False``：循环引擎在推理中途直接调用
  ``execute(tool_ctx, args)``，把结果 JSON 喂回模型；端口业务错误折叠为
  ``{"error": ...}`` 工具结果。
* ``requires_approval=True``：循环引擎不执行 ``execute``，只把参数校验成
  ``Operation.payload`` 后挂起；用户批准时，审批服务从同一注册表按
  ``operation.kind`` 取出 ``ToolSpec`` 并调用 ``execute`` 完成落库。

增删工具只需要增删注册表条目（以及写工具的参数准备函数），循环引擎与审批
流程不变。工具作用域由 ``ToolContext`` 绑定到当前会话的项目。
'''

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.formatting import truncate_text
from stsd.agent.ports import (
    EnvironmentReader,
    EnvironmentWriter,
    LibraryReader,
    LibraryWriter,
    LLMToolSpec,
    ProjectContextReader,
    RunReader,
    TaskWriter,
    TrialRunner,
)
from stsd.agent.records import (
    ProjectDocument,
    RevisionDetail,
    RunDetail,
    SectionNode,
    TrialOutcome,
)
from stsd.shared.implementation import (
    PYTEST_BASE_URL,
    PYTEST_KIND,
    InvalidImplementation,
    package_from_files,
    parse_implementation,
)
from stsd.shared.openapi import (
    InvalidOpenAPISpec,
    OpenAPIEndpointDetail,
    OpenAPIEndpointSummary,
    OpenAPIOverview,
    get_openapi_endpoint,
    summarize_openapi,
)

_TRIAL_TOOL_NAME = 'run_trial'


class ToolArgumentError(Exception):
    '''模型给出的工具参数不是合法 JSON 或缺少必需字段。'''


@dataclass(frozen=True)
class ToolContext:
    '''一次工具调用需要的端口与作用域。'''

    actor_id: str
    project_id: str
    projects: ProjectContextReader
    library: LibraryReader
    runs: RunReader
    writer: LibraryWriter
    tasks: TaskWriter
    settings: Any
    trials: TrialRunner | None = None
    environments: EnvironmentReader | None = None
    operation_provenance: Mapping[str, Any] | None = None
    environment_writer: EnvironmentWriter | None = None


ToolExecute = Callable[[ToolContext, Mapping[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True)
class ToolSpec:
    '''一个工具的完整声明；读写由 ``requires_approval`` 区分。'''

    name: str
    description: str
    parameters_schema: Mapping[str, Any]
    requires_approval: bool
    execute: ToolExecute


# ---------------------------------------------------------------------------
# 工具声明
# ---------------------------------------------------------------------------
def _parameters(
    properties: Mapping[str, Any],
    required: tuple[str, ...] = (),
    description: str = '',
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        'type': 'object',
        'properties': dict(properties),
        'required': list(required),
        'additionalProperties': False,
    }
    if description:
        schema['description'] = description
    return schema


_NULLABLE_STRING = {
    'type': ['string', 'null'],
    'description': '根节点或项目根目录时传 null 或省略，不要传字符串 "null"。',
}


def _read_specs() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name='list_project_versions',
            description=(
                '列出当前项目已注册的项目版本号，例如 ["v0.1", "v0.2"]。'
            ),
            parameters_schema=_parameters({}),
            requires_approval=False,
            execute=_list_project_versions,
        ),
        ToolSpec(
            name='list_project_environments',
            description=(
                '列出当前项目的环境配置（只读）：返回 default_env_id 与 '
                'environments 列表，每条包含 id、name、target_version、'
                'base_url、allow_trial、脱敏后的 variables / hooks，以及'
                '按角色名组织的脱敏 auth_profiles（含 kind、header_name 等）。'
                '执行时平台会为每个角色注入环境变量 '
                'STSD_AUTH_<ROLE>_HEADERS（JSON 请求头）与 '
                'STSD_AUTH_<ROLE>_TOKEN（原始 token/cookie 值），'
                '<ROLE> 为角色名大写，例如 admin -> ADMIN。'
                '敏感值只返回 {value: null, is_set, hint} 占位，不会返回'
                '明文。需要试跑时用其中的 id 作为 run_trial 的 env_id；'
                '编写 API 测试用例前先查看环境配置，复用已有角色鉴权；'
                '需要新增或修改环境/鉴权骨架时使用 upsert_project_environment '
                '提交审批。'
            ),
            parameters_schema=_parameters({}),
            requires_approval=False,
            execute=_list_project_environments,
        ),
        ToolSpec(
            name='list_version_docs',
            description=(
                '列出指定项目版本的文档目录（doc_id、name、kind、char_count），'
                '不含正文；先看目录再按 doc_id 取需要的文档。'
            ),
            parameters_schema=_parameters(
                {'proj_ver': {'type': 'string'}}, ('proj_ver',)
            ),
            requires_approval=False,
            execute=_list_version_docs,
        ),
        ToolSpec(
            name='get_version_scope',
            description=(
                '读取指定项目版本的本轮测试范围（summary、in_scope）与排除项'
                '（exclusions 及排除原因）。规划测试用例前应先核对范围，避免为'
                '排除项生成用例。'
            ),
            parameters_schema=_parameters(
                {'proj_ver': {'type': 'string'}}, ('proj_ver',)
            ),
            requires_approval=False,
            execute=_get_version_scope,
        ),
        ToolSpec(
            name='get_version_doc',
            description=(
                '按 doc_id 读取单份文档：需求等说明性文档返回完整原文；'
                'OpenAPI 文档只返回目录提示，请改用 list_openapi_endpoints '
                '与 get_openapi_endpoint 按接口查询。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'doc_id': {'type': 'string'},
                },
                ('proj_ver', 'doc_id'),
            ),
            requires_approval=False,
            execute=_get_version_doc,
        ),
        ToolSpec(
            name='list_openapi_endpoints',
            description=(
                '浏览 OpenAPI 接口目录；指定 doc_id 时只查该文档，省略时聚合'
                '该版本全部 OpenAPI 文档。可按 tag 或关键字过滤。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'doc_id': {
                        'type': ['string', 'null'],
                        'description': '可选；省略时聚合该版本全部 OpenAPI 文档。',
                    },
                    'tag': {
                        'type': ['string', 'null'],
                        'description': '可选，按接口 tag 精确过滤（忽略大小写）。',
                    },
                    'keyword': {
                        'type': ['string', 'null'],
                        'description': (
                            '可选，对 path、summary、operationId、description '
                            '做子串过滤（忽略大小写）。'
                        ),
                    },
                },
                ('proj_ver',),
            ),
            requires_approval=False,
            execute=_list_openapi_endpoints,
        ),
        ToolSpec(
            name='get_openapi_endpoint',
            description=(
                '读取单个接口的完整定义：合并后的参数、请求/响应体、鉴权要求'
                '与引用到的 Schema。省略 doc_id 时扫描该版本全部 OpenAPI 文档，'
                '多份文档命中同一接口会要求带 doc_id 重试。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'method': {'type': 'string'},
                    'path': {'type': 'string'},
                    'doc_id': {
                        'type': ['string', 'null'],
                        'description': '可选；多份 OpenAPI 文档命中同一接口时必填。',
                    },
                },
                ('proj_ver', 'method', 'path'),
            ),
            requires_approval=False,
            execute=_get_openapi_endpoint,
        ),
        ToolSpec(
            name='get_section_tree',
            description=(
                '读取某个目录下未删除的直接子节点；不传 section_id 时读项目根。'
                '测试点节点带最新修订号与状态。'
            ),
            parameters_schema=_parameters(
                {'section_id': _NULLABLE_STRING}
            ),
            requires_approval=False,
            execute=_get_section_tree,
        ),
        ToolSpec(
            name='get_testpoint_detail',
            description=(
                '读取测试点某一修订的名称、描述、状态与实现声明；不传 '
                'revision_ver 时读最新修订（草稿或已冻结）。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'revision_ver': {'type': ['integer', 'null']},
                },
                ('testpoint_id',),
            ),
            requires_approval=False,
            execute=_get_testpoint_detail,
        ),
        ToolSpec(
            name='get_implementation_files',
            description=(
                '读取某修订实现包内路径到代码文本的映射，用于生成或修复实现前'
                '了解现有代码。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'revision_ver': {'type': 'integer'},
                },
                ('testpoint_id', 'revision_ver'),
            ),
            requires_approval=False,
            execute=_get_implementation_files,
        ),
        ToolSpec(
            name='get_run_detail',
            description=(
                '读取一次任务执行的汇总统计与各修订的 status、output 输出。'
            ),
            parameters_schema=_parameters(
                {'run_id': {'type': 'string'}}, ('run_id',)
            ),
            requires_approval=False,
            execute=_get_run_detail,
        ),
    )


def _trial_spec() -> ToolSpec:
    return ToolSpec(
        name=_TRIAL_TOOL_NAME,
        description=(
            '同步试跑一条修订的实现并返回结论，不进入任务与结果系统。仅在'
            '服务端装配了执行器时可用。可选 env_id 指定项目环境配置，'
            '省略时回落到项目默认环境。'
        ),
        parameters_schema=_parameters(
            {
                'testpoint_id': {'type': 'string'},
                'revision_ver': {'type': 'integer'},
                'env_id': _NULLABLE_STRING,
            },
            ('testpoint_id', 'revision_ver'),
        ),
        requires_approval=False,
        execute=_run_trial,
    )


def _write_specs() -> tuple[ToolSpec, ...]:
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
                '为草稿修订整包设置实现。kind 缺省 pytest、inputs 缺省 '
                '["base_url"]，source 会按 files 自动生成内容哈希；该调用需要'
                '人工审批。'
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
    )


def _requirements_schema() -> dict[str, Any]:
    return {
        'type': 'array',
        'description': '该测试点关联的需求条目列表，每条至少给出 req_id。',
        'items': {
            'type': 'object',
            'properties': {
                'req_id': {
                    'type': 'string',
                    'description': '需求编号或条目标识，例如 REQ-01。',
                },
                'doc_id': {
                    'type': ['string', 'null'],
                    'description': '可选：对应版本需求文档的 doc_id。',
                },
                'title': {
                    'type': 'string',
                    'description': '可选：需求标题或简述。',
                },
                'excerpt': {
                    'type': 'string',
                    'description': '可选：需求原文关键句摘录。',
                },
            },
            'required': ['req_id'],
            'additionalProperties': False,
        },
    }


def _spec_schema() -> dict[str, Any]:
    return {
        'type': ['object', 'null'],
        'description': '结构化测试用例要素：分类、优先级、目标接口、前置条件、请求参数、期望判据与清理。',
        'properties': {
            'category': {
                'type': ['string', 'null'],
                'enum': ['normal', 'boundary', 'permission', 'exception', 'other', None],
                'description': '场景分类：normal 正常 / boundary 边界 / permission 权限 / exception 异常 / other 其他。',
            },
            'priority': {
                'type': ['string', 'null'],
                'enum': ['P0', 'P1', 'P2', 'P3', None],
                'description': '优先级：P0 / P1 / P2 / P3。',
            },
            'endpoint': {
                'type': 'string',
                'description': '目标接口，如 POST /api/orders。',
            },
            'preconditions': {
                'type': 'string',
                'description': '前置条件：依赖的初始数据、身份角色或前置状态。',
            },
            'request_params': {
                'type': 'string',
                'description': '关键请求参数、请求体与身份说明。',
            },
            'expected': {
                'type': 'string',
                'description': '期望结果与判定依据：状态码、字段、值或业务约束。',
            },
            'cleanup': {
                'type': 'string',
                'description': '测试数据清理方式（或写“只读操作无需清理”）。',
            },
        },
        'additionalProperties': False,
    }


def _implementation_schema() -> dict[str, Any]:
    return {
        'type': 'object',
        'description': (
            '实现声明：requirements 给出 python_version 与 pip，'
            'runtime_spec.main_file 必须是 files 里的路径；'
            'source 可选，不传时由 files 生成。'
        ),
        'properties': {
            'kind': {'type': 'string', 'enum': ['pytest']},
            'requirements': {
                'type': 'object',
                'properties': {
                    'python_version': {'type': 'string'},
                    'pip': {'type': 'array', 'items': {'type': 'string'}},
                },
                'required': ['python_version'],
            },
            'runtime_spec': {
                'type': 'object',
                'properties': {'main_file': {'type': 'string'}},
                'required': ['main_file'],
            },
            'inputs': {'type': 'array', 'items': {'type': 'string'}},
            'source': {'type': 'object'},
        },
        'required': ['requirements', 'runtime_spec'],
    }


def tool_specs(*, has_trials: bool = False) -> tuple[ToolSpec, ...]:
    specs = _read_specs() + _write_specs()
    if has_trials:
        specs = specs + (_trial_spec(),)
    return specs


def find_tool(
    name: str, *, has_trials: bool = True
) -> ToolSpec | None:
    for spec in tool_specs(has_trials=has_trials):
        if spec.name == name:
            return spec
    return None


def llm_tool_specs(*, has_trials: bool) -> tuple[LLMToolSpec, ...]:
    '''把注册表映射成模型请求使用的工具声明。'''

    return tuple(
        LLMToolSpec(
            name=spec.name,
            description=spec.description,
            parameters=dict(spec.parameters_schema),
        )
        for spec in tool_specs(has_trials=has_trials)
    )


# ---------------------------------------------------------------------------
# 参数解析与写工具载荷准备
# ---------------------------------------------------------------------------
def parse_arguments(raw: str) -> Mapping[str, Any]:
    '''解析模型给出的参数 JSON；空文本按空对象处理。'''

    text = raw.strip() if isinstance(raw, str) else ''
    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ToolArgumentError(
            f'arguments are not valid JSON: {exc}'
        ) from exc
    if not isinstance(value, Mapping):
        raise ToolArgumentError('arguments must be a JSON object')
    return value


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
    raise ToolArgumentError(f'unknown write tool {name!r}')


# ---------------------------------------------------------------------------
# 工具结果序列化
# ---------------------------------------------------------------------------
def tool_result(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        dict(payload), ensure_ascii=False, sort_keys=True, separators=(',', ':')
    )


def tool_error(code: str, message: str) -> str:
    return tool_result({'error': {'code': code, 'message': message}})


# ---------------------------------------------------------------------------
# 只读工具实现
# ---------------------------------------------------------------------------
def _list_project_versions(
    context: ToolContext, _arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    return {
        'versions': list(context.projects.list_versions(context.project_id))
    }


def _list_project_environments(
    context: ToolContext, _arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    reader = context.environments
    if reader is None:
        raise ToolFailure(
            'TOOL_UNAVAILABLE',
            'list_project_environments is not available in this session',
        )
    return reader.list_environments(context.project_id)


def _list_version_docs(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    documents = context.projects.list_version_docs(
        context.project_id, proj_ver
    )
    if documents is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    return {
        'proj_ver': proj_ver,
        'documents': [
            {
                'doc_id': document.doc_id,
                'name': document.name,
                'kind': document.kind,
                'char_count': document.char_count,
            }
            for document in documents
        ],
    }


def _get_version_scope(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    getter = getattr(context.projects, 'get_version_scope', None)
    if getter is None:
        return {
            'proj_ver': proj_ver,
            'summary': '',
            'in_scope': [],
            'exclusions': [],
        }
    scope = getter(context.project_id, proj_ver)
    if scope is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    return {
        'proj_ver': proj_ver,
        'summary': scope.summary,
        'in_scope': [
            {
                'kind': item.kind,
                'ref': item.ref,
                'title': item.title,
                'note': item.note,
            }
            for item in scope.in_scope
        ],
        'exclusions': [
            {
                'target': item.target,
                'reason': item.reason,
            }
            for item in scope.exclusions
        ],
    }


def _get_version_doc(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    doc_id = _required_text(arguments, 'doc_id')
    document = _version_document(context, proj_ver, doc_id)
    if document.kind == 'openapi':
        return {
            'proj_ver': proj_ver,
            'doc_id': document.doc_id,
            'name': document.name,
            'kind': document.kind,
            'endpoint_count': _endpoint_count(document.text),
            'message': (
                '这是 OpenAPI 接口文档，不直接返回原文；请使用 '
                'list_openapi_endpoints 浏览/过滤接口，再用 '
                'get_openapi_endpoint 读取单个接口的完整定义。'
            ),
        }
    payload: dict[str, Any] = {
        'proj_ver': proj_ver,
        'doc_id': document.doc_id,
        'name': document.name,
        'kind': document.kind,
        'text': document.text,
    }
    if len(document.text) > context.settings.docs_char_limit:
        payload['truncated'] = True
    return payload


def _list_openapi_endpoints(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    doc_id = _optional_text(arguments, 'doc_id')
    tag = _optional_text(arguments, 'tag')
    keyword = _optional_text(arguments, 'keyword')
    if doc_id is not None:
        documents = (_openapi_document(context, proj_ver, doc_id),)
    else:
        documents = _openapi_documents(context, proj_ver)
    catalog: list[Mapping[str, Any]] = []
    endpoints: list[Mapping[str, Any]] = []
    parse_errors: list[str] = []
    for document in documents:
        try:
            overview = summarize_openapi(
                document.text, tag=tag, keyword=keyword
            )
        except InvalidOpenAPISpec as exc:
            parse_errors.append(f'{document.doc_id}: {exc}')
            continue
        catalog.append(_catalog_payload(document, overview))
        endpoints.extend(
            _endpoint_payload(document, endpoint)
            for endpoint in overview.endpoints
        )
    if not catalog:
        raise ToolFailure(
            'INVALID_OPENAPI',
            '; '.join(parse_errors) or 'no parsable openapi document',
        )
    return {
        'proj_ver': proj_ver,
        'total_endpoints': len(endpoints),
        'documents': catalog,
        'endpoints': endpoints,
    }


def _get_openapi_endpoint(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    method = _required_text(arguments, 'method')
    path = _required_text(arguments, 'path')
    doc_id = _optional_text(arguments, 'doc_id')
    if doc_id is not None:
        documents = (_openapi_document(context, proj_ver, doc_id),)
    else:
        documents = _openapi_documents(context, proj_ver)
    matches: list[tuple[ProjectDocument, OpenAPIEndpointDetail]] = []
    parse_errors: list[str] = []
    for document in documents:
        try:
            detail = get_openapi_endpoint(document.text, method, path)
        except InvalidOpenAPISpec as exc:
            parse_errors.append(f'{document.doc_id}: {exc}')
            continue
        if detail is not None:
            matches.append((document, detail))
    if not matches:
        if parse_errors and len(parse_errors) == len(documents):
            raise ToolFailure(
                'INVALID_OPENAPI',
                '; '.join(parse_errors),
            )
        raise ToolFailure(
            'ENDPOINT_NOT_FOUND',
            f'openapi documents have no endpoint {method.upper()} {path!r}',
        )
    if len(matches) > 1:
        candidates = ', '.join(
            f'{document.doc_id}（{document.name}）'
            for document, _detail in matches
        )
        raise ToolFailure(
            'AMBIGUOUS_ENDPOINT',
            f'{method.upper()} {path!r} exists in multiple openapi '
            f'documents: {candidates}; retry with doc_id',
        )
    document, detail = matches[0]
    payload: dict[str, Any] = {
        'proj_ver': proj_ver,
        'doc_id': document.doc_id,
        'doc_name': document.name,
        'method': detail.method,
        'path': detail.path,
        'servers': list(detail.servers),
        'operation': dict(detail.operation),
        'effective_security': [
            dict(item) for item in detail.effective_security
        ],
        'security_schemes': dict(detail.security_schemes),
        'schemas': dict(detail.schemas),
    }
    if len(tool_result(payload)) > context.settings.docs_char_limit:
        payload['truncated'] = True
    return payload


def _version_documents(
    context: ToolContext, proj_ver: str
) -> tuple[ProjectDocument, ...]:
    documents = context.projects.get_version_docs(
        context.project_id, proj_ver
    )
    if documents is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    return documents


def _version_document(
    context: ToolContext, proj_ver: str, doc_id: str
) -> ProjectDocument:
    lookup = context.projects.get_version_doc(
        context.project_id, proj_ver, doc_id
    )
    if not lookup.version_exists:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    if lookup.document is None:
        raise ToolFailure(
            'DOCUMENT_NOT_FOUND',
            f'project version {proj_ver!r} has no document {doc_id!r}',
        )
    return lookup.document


def _openapi_documents(
    context: ToolContext, proj_ver: str
) -> tuple[ProjectDocument, ...]:
    documents = tuple(
        document
        for document in _version_documents(context, proj_ver)
        if document.kind == 'openapi'
    )
    if not documents:
        raise ToolFailure(
            'OPENAPI_NOT_FOUND',
            f'project version {proj_ver!r} has no openapi document',
        )
    return documents


def _openapi_document(
    context: ToolContext, proj_ver: str, doc_id: str
) -> ProjectDocument:
    document = _version_document(context, proj_ver, doc_id)
    if document.kind != 'openapi':
        raise ToolFailure(
            'INVALID_ARGUMENT',
            f'document {doc_id!r} is not an openapi document',
        )
    return document


def _endpoint_count(text: str) -> int | None:
    try:
        return len(summarize_openapi(text).endpoints)
    except InvalidOpenAPISpec:
        return None


def _catalog_payload(
    document: ProjectDocument, overview: OpenAPIOverview
) -> Mapping[str, Any]:
    return {
        'doc_id': document.doc_id,
        'doc_name': document.name,
        'spec_version': overview.spec_version,
        'servers': list(overview.servers),
        'security_schemes': list(overview.security_schemes),
        'endpoint_count': len(overview.endpoints),
    }


def _endpoint_payload(
    document: ProjectDocument, endpoint: OpenAPIEndpointSummary
) -> Mapping[str, Any]:
    return {
        'doc_id': document.doc_id,
        'doc_name': document.name,
        'method': endpoint.method,
        'path': endpoint.path,
        'summary': endpoint.summary,
        'operation_id': endpoint.operation_id,
        'tags': list(endpoint.tags),
        'deprecated': endpoint.deprecated,
    }


def _get_section_tree(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    section_id = _optional_text(arguments, 'section_id')
    nodes = context.library.get_section_tree(
        context.project_id, section_id
    )
    if nodes is None:
        raise ToolFailure(
            'SECTION_NOT_FOUND',
            f'section {section_id!r} not found'
            if section_id
            else 'project root is not readable',
        )
    return {
        'section_id': section_id,
        'nodes': [_section_node_dict(node) for node in nodes],
    }


def _get_testpoint_detail(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    testpoint_id = _required_text(arguments, 'testpoint_id')
    revision_ver = _optional_positive_int(arguments, 'revision_ver')
    if revision_ver is None:
        detail = context.library.get_testpoint_latest(
            context.project_id, testpoint_id
        )
        if detail is None:
            raise ToolFailure(
                'TESTPOINT_NOT_FOUND',
                f'testpoint {testpoint_id!r} not found',
            )
    else:
        detail = context.library.get_testpoint_detail(
            context.project_id, testpoint_id, revision_ver
        )
        if detail is None:
            raise ToolFailure(
                'REVISION_NOT_FOUND',
                f'revision {revision_ver} of testpoint {testpoint_id!r} '
                'not found',
            )
    return _detail_dict(detail)


def _get_implementation_files(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    testpoint_id = _required_text(arguments, 'testpoint_id')
    revision_ver = _required_positive_int(arguments, 'revision_ver')
    # 先用项目作用域内的详情确认归属，不能凭 ID 读其他项目的实现。
    detail = context.library.get_testpoint_detail(
        context.project_id, testpoint_id, revision_ver
    )
    if detail is None:
        raise ToolFailure(
            'REVISION_NOT_FOUND',
            f'revision {revision_ver} of testpoint {testpoint_id!r} '
            'not found',
        )
    files = context.library.get_implementation_files(
        testpoint_id, revision_ver
    )
    if files is None:
        raise ToolFailure(
            'IMPLEMENTATION_REQUIRED',
            f'revision {revision_ver} of testpoint {testpoint_id!r} has no '
            'readable implementation',
        )
    return {
        'testpoint_id': testpoint_id,
        'revision_ver': revision_ver,
        'files': dict(files),
    }


def _get_run_detail(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    run_id = _required_text(arguments, 'run_id')
    run = context.runs.get_run(context.project_id, run_id)
    if run is None:
        raise ToolFailure('RUN_NOT_FOUND', f'run {run_id!r} not found')
    return _run_dict(run, limit=context.settings.tool_output_char_limit)


def _run_trial(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    trials = context.trials
    if trials is None:
        raise ToolFailure(
            'TOOL_UNAVAILABLE', 'run_trial is not available in this session'
        )
    testpoint_id = _required_text(arguments, 'testpoint_id')
    revision_ver = _required_positive_int(arguments, 'revision_ver')
    env_id = _optional_text(arguments, 'env_id')
    detail = context.library.get_testpoint_detail(
        context.project_id, testpoint_id, revision_ver
    )
    if detail is None:
        raise ToolFailure(
            'REVISION_NOT_FOUND',
            f'revision {revision_ver} of testpoint {testpoint_id!r} '
            'not found',
        )
    if env_id is None:
        outcome = trials.run_trial(
            context.actor_id, testpoint_id, revision_ver
        )
    else:
        outcome = trials.run_trial(
            context.actor_id, testpoint_id, revision_ver, env_id
        )
    return _trial_dict(
        testpoint_id,
        revision_ver,
        outcome,
        limit=context.settings.tool_output_char_limit,
    )


# ---------------------------------------------------------------------------
# 写工具实现（仅在审批通过后由审批服务调用）
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# 写工具参数准备
# ---------------------------------------------------------------------------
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

    ``tools.py`` 属于纯逻辑模块，不能跨层 import 环境配置模块；这里只做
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
            elif key == 'headers' and isinstance(item, Mapping):
                profile[key] = _sanitize_secret_map(item)
            elif key == 'body':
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


# ---------------------------------------------------------------------------
# 序列化辅助
# ---------------------------------------------------------------------------
def _section_node_dict(node: SectionNode) -> dict[str, Any]:
    payload: dict[str, Any] = {
        'node_type': node.node_type,
        'node_id': node.node_id,
        'parent_id': node.parent_id,
        'name': node.name,
        'latest_revision_ver': node.latest_revision_ver,
        'latest_revision_status': node.latest_revision_status,
        'latest_frozen_revision_ver': node.latest_frozen_revision_ver,
    }
    if node.node_type == 'testpoint':
        payload['requirement_ids'] = list(node.requirement_ids)
        payload['category'] = node.category
    return payload


def _detail_dict(detail: RevisionDetail) -> dict[str, Any]:
    return {
        'testpoint_id': detail.testpoint_id,
        'project_id': detail.project_id,
        'revision_ver': detail.revision_ver,
        'name': detail.name,
        'description': detail.description,
        'proj_ver': detail.proj_ver,
        'status': detail.status,
        'testpoint_deleted': detail.testpoint_deleted,
        'requirements': [dict(item) for item in detail.requirements],
        'spec': None if detail.spec is None else dict(detail.spec),
        'implementation': (
            detail.implementation.to_dict()
            if detail.implementation is not None
            else None
        ),
    }


def _run_dict(run: RunDetail, *, limit: int) -> dict[str, Any]:
    return {
        'run_id': run.run_id,
        'task_id': run.task_id,
        'received_at': run.received_at,
        'counts': dict(run.counts),
        'results': [
            {
                'testpoint_id': result.testpoint_id,
                'revision_ver': result.revision_ver,
                'status': result.status,
                'output': truncate_text(result.output, limit),
                'duration_ms': result.duration_ms,
            }
            for result in run.results
        ],
    }


def _trial_dict(
    testpoint_id: str,
    revision_ver: int,
    outcome: TrialOutcome,
    *,
    limit: int,
) -> dict[str, Any]:
    return {
        'testpoint_id': testpoint_id,
        'revision_ver': revision_ver,
        'status': outcome.status,
        'output': truncate_text(outcome.output, limit),
        'duration_ms': outcome.duration_ms,
    }


# ---------------------------------------------------------------------------
# 参数辅助
# ---------------------------------------------------------------------------
def _required_text(arguments: Mapping[str, Any], field: str) -> str:
    value = arguments.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f'{field} must be a non-empty string')
    return value.strip()


def _optional_text(arguments: Mapping[str, Any], field: str) -> str | None:
    value = arguments.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(
            f'{field} must be a non-empty string or null'
        )
    return value.strip()


def _required_positive_int(arguments: Mapping[str, Any], field: str) -> int:
    value = _optional_positive_int(arguments, field)
    if value is None:
        raise ToolArgumentError(f'{field} is required')
    return value


def _optional_positive_int(
    arguments: Mapping[str, Any], field: str
) -> int | None:
    value = arguments.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ToolArgumentError(f'{field} must be a positive integer')
    return value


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
