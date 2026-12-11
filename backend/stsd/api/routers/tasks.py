'''任务规划的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.api.deps import ActorDep, ContextDep
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddTaskItemsRequest,
    CreateTaskRequest,
    RenameTaskRequest,
    TaskItemsRequest,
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
    StartTask,
    StartTaskResult,
    TaskSummary,
    TaskView,
)

router = APIRouter(
    prefix='/api', tags=['task'], responses=ERROR_RESPONSES
)


@router.post(
    '/projects/{project_id}/tasks', status_code=201
)
def create_task(
    project_id: str, payload: CreateTaskRequest, context: ContextDep
) -> CreateTaskResult:
    return context.task.planning.create_task(
        CreateTask(
            project_id=project_id,
            project_version=payload.project_version,
            title=payload.title,
        )
    )


@router.get('/projects/{project_id}/tasks')
def list_tasks(
    project_id: str, context: ContextDep
) -> list[TaskSummary]:
    return context.task.planning.list_tasks(
        ListTasks(project_id=project_id)
    )


@router.get('/projects/{project_id}/tasks/{task_id}')
def get_task(
    project_id: str, task_id: str, context: ContextDep
) -> TaskView:
    return context.task.planning.get_task(
        GetTask(project_id=project_id, task_id=task_id)
    )


@router.patch(
    '/projects/{project_id}/tasks/{task_id}'
)
def rename_task(
    project_id: str,
    task_id: str,
    payload: RenameTaskRequest,
    context: ContextDep,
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
    project_id: str, task_id: str, context: ContextDep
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
    actor: ActorDep,
) -> StartTaskResult:
    return context.task.planning.start_task(
        StartTask(
            project_id=project_id, task_id=task_id, actor_id=actor
        )
    )
