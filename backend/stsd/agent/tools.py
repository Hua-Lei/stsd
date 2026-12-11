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

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.formatting import truncate_text
from stsd.agent.ports import (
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
    Implementation,
    InvalidImplementation,
    package_from_files,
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
            name='get_version_docs',
            description=(
                '读取指定项目版本的文档原文，可按 requirements/openapi 过滤。'
                '文档过长时会被安全截断。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'kind': {
                        'type': ['string', 'null'],
                        'enum': ['requirements', 'openapi', None],
                    },
                },
                ('proj_ver',),
            ),
            requires_approval=False,
            execute=_get_version_docs,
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
            '服务端装配了执行器时可用。'
        ),
        parameters_schema=_parameters(
            {
                'testpoint_id': {'type': 'string'},
                'revision_ver': {'type': 'integer'},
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
                '在目录下新建测试点并产生第一条草稿修订。该调用需要人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'section_id': {'type': 'string'},
                    'proj_ver': {'type': 'string'},
                    'name': {'type': 'string'},
                    'description': {'type': 'string'},
                },
                ('section_id', 'proj_ver', 'name'),
            ),
            requires_approval=True,
            execute=_add_testpoint,
        ),
        ToolSpec(
            name='revise_testpoint',
            description=(
                '为既有测试点产生一条新修订。该调用需要人工审批。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'proj_ver': {'type': 'string'},
                    'name': {'type': 'string'},
                    'description': {'type': 'string'},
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
    )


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
        return {
            'section_id': _required_text(arguments, 'section_id'),
            'proj_ver': _required_text(arguments, 'proj_ver'),
            'name': _required_text(arguments, 'name'),
            'description': _optional_text(arguments, 'description') or '',
        }
    if name == 'revise_testpoint':
        return {
            'testpoint_id': _required_text(arguments, 'testpoint_id'),
            'proj_ver': _required_text(arguments, 'proj_ver'),
            'name': _required_text(arguments, 'name'),
            'description': _optional_text(arguments, 'description') or '',
        }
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


def _get_version_docs(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    kind = _optional_text(arguments, 'kind')
    if kind is not None and kind not in ('requirements', 'openapi'):
        raise ToolArgumentError(
            "kind must be 'requirements', 'openapi' or null"
        )
    documents = context.projects.get_version_docs(
        context.project_id, proj_ver
    )
    if documents is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    picked = [
        document
        for document in documents
        if kind is None or document.kind == kind
    ]
    return _version_docs_payload(
        proj_ver, picked, limit=context.settings.docs_char_limit
    )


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
    detail = context.library.get_testpoint_detail(
        context.project_id, testpoint_id, revision_ver
    )
    if detail is None:
        raise ToolFailure(
            'REVISION_NOT_FOUND',
            f'revision {revision_ver} of testpoint {testpoint_id!r} '
            'not found',
        )
    outcome = trials.run_trial(
        context.actor_id, testpoint_id, revision_ver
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


def _add_testpoint(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    return context.writer.add_testpoint(
        context.actor_id,
        context.project_id,
        payload['section_id'],
        payload['name'],
        payload['proj_ver'],
        payload.get('description', ''),
    )


def _revise_testpoint(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    return context.writer.revise_testpoint(
        context.actor_id,
        payload['testpoint_id'],
        payload['proj_ver'],
        payload['name'],
        payload.get('description', ''),
    )


def _set_implementation(
    context: ToolContext, payload: Mapping[str, Any]
) -> Mapping[str, Any]:
    return context.writer.set_implementation(
        context.actor_id,
        payload['testpoint_id'],
        payload['revision_ver'],
        payload['implementation'],
        payload['files'],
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


# ---------------------------------------------------------------------------
# 写工具参数准备
# ---------------------------------------------------------------------------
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
        implementation = Implementation.from_dict(declaration)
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
def _version_docs_payload(
    proj_ver: str,
    documents: Sequence[ProjectDocument],
    *,
    limit: int,
) -> dict[str, Any]:
    return {
        'proj_ver': proj_ver,
        'documents': [
            {
                'kind': document.kind,
                'text': truncate_text(document.text, limit),
            }
            for document in documents
        ],
    }


def _section_node_dict(node: SectionNode) -> dict[str, Any]:
    return {
        'node_type': node.node_type,
        'node_id': node.node_id,
        'parent_id': node.parent_id,
        'name': node.name,
        'latest_revision_ver': node.latest_revision_ver,
        'latest_revision_status': node.latest_revision_status,
        'latest_frozen_revision_ver': node.latest_frozen_revision_ver,
    }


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
