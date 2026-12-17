'''执行器的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.api.deps import (
    ContextDep,
    ProjectMemberDep,
    TestpointMemberDep,
)
from stsd.api.schemas import ERROR_RESPONSES, TrialRequest
from stsd.executor import ExecutionStatus, RevisionOutcome

router = APIRouter(
    prefix='/api', tags=['execution'], responses=ERROR_RESPONSES
)


@router.get(
    '/projects/{project_id}/tasks/{task_id}/executions/latest',
)
def get_latest_execution(
    project_id: str,
    task_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ExecutionStatus:
    '''读取任务最近一次执行在队列中的状态。'''

    return context.executor.get_task_execution(project_id, task_id)


@router.post(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}/trial',
)
def trial_revision(
    testpoint_id: str,
    revision_ver: int,
    context: ContextDep,
    actor: TestpointMemberDep,
    payload: TrialRequest | None = None,
) -> RevisionOutcome:
    '''同步试跑一条修订；可指定 env_id，省略时回落到项目默认环境。'''

    return context.executor.exec_testcase_for_test(
        actor,
        testpoint_id,
        revision_ver,
        payload.env_id if payload is not None else None,
    )
