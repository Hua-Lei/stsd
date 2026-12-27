'''结果系统的 HTTP 路由。'''

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from stsd.api.deps import (
    ActorDep,
    ContextDep,
    RunMemberDep,
    accessible_project_ids,
    ensure_project_member,
    ensure_run_member,
    ensure_task_member,
)
from stsd.api.schemas import ERROR_RESPONSES
from stsd.task.planning import ListTasks
from stsd.task.results import (
    CompareRuns,
    GetRevisionTraces,
    GetRun,
    ListRuns,
    RunComparisonView,
    RunSummary,
    RunView,
)

router = APIRouter(
    prefix='/api', tags=['results'], responses=ERROR_RESPONSES
)


@router.get('/results/runs')
def list_runs(
    context: ContextDep,
    actor: ActorDep,
    task_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    limit: int = Query(default=50),
) -> list[RunSummary]:
    if task_id is not None:
        ensure_task_member(context, task_id, actor)
        return context.task.results.list_runs(
            ListRuns(task_id=task_id, limit=limit)
        )
    if project_id is not None:
        ensure_project_member(context, project_id, actor)
        project_ids: set[str] = {project_id}
    else:
        project_ids = accessible_project_ids(context, actor)
    if not project_ids:
        return []
    allowed_task_ids = tuple(
        task.task_id
        for pid in sorted(project_ids)
        for task in context.task.planning.list_tasks(ListTasks(project_id=pid))
    )
    if not allowed_task_ids:
        return []
    return context.task.results.list_runs(
        ListRuns(task_id=None, limit=limit, task_ids=allowed_task_ids)
    )


@router.get('/results/compare')
def compare_runs(
    context: ContextDep,
    actor: ActorDep,
    base_run_id: str = Query(...),
    target_run_id: str = Query(...),
) -> RunComparisonView:
    '''按 testpoint_id 对齐两次执行并返回差异。'''

    ensure_run_member(context, base_run_id, actor)
    ensure_run_member(context, target_run_id, actor)
    return context.task.results.compare_runs(
        CompareRuns(
            base_run_id=base_run_id, target_run_id=target_run_id
        )
    )


@router.get('/results/runs/{run_id}')
def get_run(
    run_id: str, context: ContextDep, actor: RunMemberDep
) -> RunView:
    return context.task.results.get_run(GetRun(run_id=run_id))


@router.get(
    '/results/runs/{run_id}/results/{testpoint_id}'
    '/{revision_ver}/traces',
)
def get_revision_traces(
    run_id: str,
    testpoint_id: str,
    revision_ver: int,
    context: ContextDep,
    actor: RunMemberDep,
) -> list[dict[str, Any]]:
    '''按需读取一条修订的 HTTP 现场证据；列表与详情接口不带正文。'''

    return [
        trace.to_dict()
        for trace in context.task.results.get_revision_traces(
            GetRevisionTraces(
                run_id=run_id,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
            )
        )
    ]
