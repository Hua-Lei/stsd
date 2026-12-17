"""任务运行详情与单条修订试跑只读工具。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.formatting import truncate_text
from stsd.agent.records import RunDetail, TrialOutcome

from .common import (
    _NULLABLE_STRING,
    ToolContext,
    ToolSpec,
    _optional_text,
    _parameters,
    _required_positive_int,
    _required_text,
)

_TRIAL_TOOL_NAME = 'run_trial'


def tool_specs() -> tuple[ToolSpec, ...]:
    return (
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


def trial_spec() -> ToolSpec:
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
