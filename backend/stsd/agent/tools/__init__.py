'''Agent 自描述工具注册表（按领域拆分为包）。

每个工具统一声明为 ``ToolSpec(name, description, parameters_schema,
requires_approval, execute)``：只读工具直接执行；写工具被拦截为待审批操作，
经人工同意后才由审批服务调用对应实现。领域实现分布在：

* ``project_docs``：项目版本、环境、文档与 OpenAPI 只读工具；
* ``library_read``：用例树、测试点与实现只读工具；
* ``execution``：运行详情与试跑工具；
* ``writes``：审批写工具与写参数预校验；
* ``common``：公共类型、Schema 构造、参数校验与结果序列化。

增删工具只需要调整对应领域模块的 ``tool_specs()`` 与写参数准备函数，循环
引擎与审批流程不变。工具作用域由 ``ToolContext`` 绑定到当前会话的项目。
'''

from __future__ import annotations

from stsd.agent.ports import LLMToolSpec

from . import execution, library_read, project_docs, writes
from .common import (
    ToolArgumentError,
    ToolContext,
    ToolExecute,
    ToolSpec,
    parse_arguments,
    tool_error,
    tool_result,
)
from .writes import (
    prepare_write_arguments,
    sanitize_environment_write_payload,
)

_TRIAL_TOOL_NAME = execution._TRIAL_TOOL_NAME


def _read_specs() -> tuple[ToolSpec, ...]:
    return (
        project_docs.tool_specs()
        + library_read.tool_specs()
        + execution.tool_specs()
    )


def _write_specs() -> tuple[ToolSpec, ...]:
    return writes.tool_specs()


def _trial_spec() -> ToolSpec:
    return execution.trial_spec()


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


__all__ = [
    'ToolArgumentError',
    'ToolContext',
    'ToolExecute',
    'ToolSpec',
    'find_tool',
    'llm_tool_specs',
    'parse_arguments',
    'prepare_write_arguments',
    'sanitize_environment_write_payload',
    'tool_error',
    'tool_result',
    'tool_specs',
]
