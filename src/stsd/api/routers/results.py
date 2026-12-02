'''结果系统的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter, Query

from stsd.api.deps import ContextDep
from stsd.api.schemas import ERROR_RESPONSES
from stsd.task.results import GetRun, ListRuns, RunSummary, RunView

router = APIRouter(
    prefix='/api', tags=['results'], responses=ERROR_RESPONSES
)


@router.get('/results/runs')
def list_runs(
    context: ContextDep,
    task_id: str | None = Query(default=None),
    limit: int = Query(default=50),
) -> list[RunSummary]:
    return context.task.results.list_runs(
        ListRuns(task_id=task_id, limit=limit)
    )


@router.get('/results/runs/{run_id}')
def get_run(run_id: str, context: ContextDep) -> RunView:
    return context.task.results.get_run(GetRun(run_id=run_id))
