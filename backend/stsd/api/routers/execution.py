'''执行器的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.api.deps import ActorDep, ContextDep
from stsd.api.schemas import ERROR_RESPONSES
from stsd.executor import RevisionOutcome

router = APIRouter(
    prefix='/api', tags=['execution'], responses=ERROR_RESPONSES
)


@router.post(
    '/library/testpoints/{testpoint_id}/revisions/{revision_ver}/trial',
)
def trial_revision(
    testpoint_id: str,
    revision_ver: int,
    context: ContextDep,
    actor: ActorDep,
) -> RevisionOutcome:
    '''同步试跑一条修订；结果直接返回，不进入任务与结果系统。'''

    return context.executor.exec_testcase_for_test(
        actor, testpoint_id, revision_ver
    )
