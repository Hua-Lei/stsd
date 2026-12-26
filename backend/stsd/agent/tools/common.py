"""工具注册表的公共类型、Schema 构造、结果序列化与参数校验辅助。"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from stsd.agent.ports import (
    EnvironmentReader,
    EnvironmentWriter,
    LibraryReader,
    LibraryWriter,
    ProjectContextReader,
    RunReader,
    ScopeWriter,
    TaskWriter,
    TrialRunner,
)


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
    scope_writer: ScopeWriter | None = None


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
            '实现声明：支持 pytest（功能/接口测试）与 k6（性能/压力测试）。'
            'pytest 需在 requirements 提供 python_version（及可选 pip）；'
            'k6 可在 requirements 提供 k6_version，并在 runtime_spec 提供可选 '
            'vus、duration、iterations。runtime_spec.main_file 必须是 files 里的路径；'
            'source 可选，不传时由 files 生成。'
        ),
        'properties': {
            'kind': {'type': 'string', 'enum': ['pytest', 'k6']},
            'requirements': {
                'type': 'object',
                'properties': {
                    'python_version': {'type': 'string'},
                    'pip': {'type': 'array', 'items': {'type': 'string'}},
                    'k6_version': {'type': 'string'},
                },
            },
            'runtime_spec': {
                'type': 'object',
                'properties': {
                    'main_file': {'type': 'string'},
                    'vus': {'type': 'integer', 'minimum': 1},
                    'duration': {'type': 'string'},
                    'iterations': {'type': 'integer', 'minimum': 1},
                },
                'required': ['main_file'],
            },
            'inputs': {'type': 'array', 'items': {'type': 'string'}},
            'source': {'type': 'object'},
        },
        'required': ['runtime_spec'],
    }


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


def tool_result(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        dict(payload), ensure_ascii=False, sort_keys=True, separators=(',', ':')
    )


def tool_error(code: str, message: str) -> str:
    return tool_result({'error': {'code': code, 'message': message}})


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
