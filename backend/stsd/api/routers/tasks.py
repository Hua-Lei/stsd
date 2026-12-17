'''任务规划的 HTTP 路由。'''

from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter

from stsd.api.deps import ContextDep, ProjectMemberDep
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddTaskItemsRequest,
    CreateTaskRequest,
    RenameTaskRequest,
    SetTaskEnvironmentRequest,
    TaskItemsRequest,
)
from stsd.shared.env_config import (
    EnvironmentConfig,
    InvalidEnvironmentConfig,
)
from stsd.task.planning import (
    AddItems,
    AddItemsResult,
    CreateTask,
    CreateTaskResult,
    GetTask,
    ListTasks,
    LockTask,
    LockTaskResult,
    RemoveItems,
    RemoveItemsResult,
    RenameTask,
    RenameTaskResult,
    SetTaskEnvironment,
    SetTaskEnvironmentResult,
    StartTask,
    StartTaskResult,
    TaskSummary,
    TaskView,
)

router = APIRouter(
    prefix='/api', tags=['task'], responses=ERROR_RESPONSES
)


def _masked_task(view: TaskView) -> TaskView:
    '''任务快照暴露到 HTTP 前同样脱敏，内部执行读取保留明文。'''

    snapshot = view.config_snapshot
    if not isinstance(snapshot, dict) or not snapshot:
        return view
    try:
        masked = EnvironmentConfig.from_dict(snapshot).masked_dict()
    except InvalidEnvironmentConfig:
        masked = {}
    return replace(view, config_snapshot=masked)


@router.post(
    '/projects/{project_id}/tasks', status_code=201
)
def create_task(
    project_id: str,
    payload: CreateTaskRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> CreateTaskResult:
    return context.task.planning.create_task(
        CreateTask(
            project_id=project_id,
            project_version=payload.project_version,
            title=payload.title,
            env_id=payload.env_id,
            source_task_id=payload.source_task_id,
            source_run_id=payload.source_run_id,
        )
    )


@router.get('/projects/{project_id}/tasks')
def list_tasks(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
) -> list[TaskSummary]:
    return context.task.planning.list_tasks(
        ListTasks(project_id=project_id)
    )


@router.get('/projects/{project_id}/tasks/{task_id}')
def get_task(
    project_id: str,
    task_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> TaskView:
    return _masked_task(
        context.task.planning.get_task(
            GetTask(project_id=project_id, task_id=task_id)
        )
    )


@router.put(
    '/projects/{project_id}/tasks/{task_id}/environment',
)
def set_task_environment(
    project_id: str,
    task_id: str,
    payload: SetTaskEnvironmentRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> SetTaskEnvironmentResult:
    return context.task.planning.set_task_environment(
        SetTaskEnvironment(
            project_id=project_id, task_id=task_id, env_id=payload.env_id
        )
    )


@router.patch(
    '/projects/{project_id}/tasks/{task_id}'
)
def rename_task(
    project_id: str,
    task_id: str,
    payload: RenameTaskRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> RenameTaskResult:
    return context.task.planning.rename_task(
        RenameTask(
            project_id=project_id, task_id=task_id, title=payload.title
        )
    )


@router.post(
    '/projects/{project_id}/tasks/{task_id}/items',
)
def add_items(
    project_id: str,
    task_id: str,
    payload: AddTaskItemsRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AddItemsResult:
    return context.task.planning.add_items(
        AddItems(
            project_id=project_id,
            task_id=task_id,
            testpoint_ids=payload.testpoint_ids,
            pin_versions=payload.pin_versions,
        )
    )


@router.post(
    '/projects/{project_id}/tasks/{task_id}/items/remove',
)
def remove_items(
    project_id: str,
    task_id: str,
    payload: TaskItemsRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> RemoveItemsResult:
    return context.task.planning.remove_items(
        RemoveItems(
            project_id=project_id,
            task_id=task_id,
            testpoint_ids=payload.testpoint_ids,
        )
    )


@router.post(
    '/projects/{project_id}/tasks/{task_id}/lock',
)
def lock_task(
    project_id: str,
    task_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> LockTaskResult:
    return context.task.planning.lock_task(
        LockTask(project_id=project_id, task_id=task_id)
    )


@router.post(
    '/projects/{project_id}/tasks/{task_id}/start',
    status_code=202,
)
def start_task(
    project_id: str,
    task_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> StartTaskResult:
    return context.task.planning.start_task(
        StartTask(
            project_id=project_id, task_id=task_id, actor_id=actor
        )
    )
