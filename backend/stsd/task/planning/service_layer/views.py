"""规划子模块的读模型与写操作回执。"""

from __future__ import annotations

from dataclasses import dataclass

from ...common import to_iso
from ..domain.model import Task, TaskItem


@dataclass(frozen=True)
class TaskItemView:
    seq: int
    testpoint_id: str
    revision_ver: int
    name: str


@dataclass(frozen=True)
class TaskSummary:
    task_id: str
    project_id: str
    project_version: str
    title: str | None
    status: str
    rev: int
    item_count: int
    created_at: str | None
    updated_at: str | None
    env_id: str | None = None
    source_task_id: str | None = None
    source_run_id: str | None = None


@dataclass(frozen=True)
class TaskView(TaskSummary):
    items: tuple[TaskItemView, ...] = ()
    config_snapshot: dict[str, object] | None = None


@dataclass(frozen=True)
class SetTaskEnvironmentResult:
    task_id: str
    env_id: str | None
    rev: int


@dataclass(frozen=True)
# 用于 AddItemsResult 中的 rejected 字段，表示被拒绝的条目
class RejectedItem:
    testpoint_id: str
    reason: str


@dataclass(frozen=True)
class CreateTaskResult:
    task_id: str
    status: str


@dataclass(frozen=True)
class RenameTaskResult:
    task_id: str
    title: str | None
    rev: int


@dataclass(frozen=True)
class AddItemsResult:
    task_id: str
    rev: int
    added: tuple[TaskItemView, ...] = ()
    rejected: tuple[RejectedItem, ...] = ()


@dataclass(frozen=True)
class RemoveItemsResult:
    task_id: str
    rev: int
    removed: tuple[str, ...] = ()
    not_found: tuple[str, ...] = ()


@dataclass(frozen=True)
class LockTaskResult:
    task_id: str
    status: str
    item_count: int


@dataclass(frozen=True)
class StartTaskResult:
    task_id: str
    status: str


def item_view(item: TaskItem) -> TaskItemView:
    return TaskItemView(
        seq=item.seq,
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        name=item.name,
    )


def summary(task: Task) -> TaskSummary:
    return TaskSummary(
        task_id=task.task_id,
        project_id=task.project_id,
        project_version=task.project_version,
        title=task.title,
        status=task.status.value,
        rev=task.rev,
        item_count=task.item_count,
        created_at=to_iso(task.created_at),
        updated_at=to_iso(task.updated_at),
        env_id=task.env_id,
        source_task_id=task.source_task_id,
        source_run_id=task.source_run_id,
    )


def detail(task: Task) -> TaskView:
    head = summary(task)
    return TaskView(
        **{
            # for field in TaskSummary.__dataclass_fields__  遍历 TaskSummary 的字段
            # getattr(head, field) 获取 head 对象 与 field 同名的字段的字段值
            field: getattr(head, field)
            for field in TaskSummary.__dataclass_fields__
        },
        items=tuple(item_view(item) for item in task.items),
        config_snapshot=(
            dict(task.config_snapshot)
            if isinstance(task.config_snapshot, dict)
            else None
        ),
    )


