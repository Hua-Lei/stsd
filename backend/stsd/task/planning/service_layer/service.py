"""规划子模块的应用层。

规划只回答一个问题：一份任务里按顺序引用了哪些已冻结修订。它不读实现
正文、不计算内容指纹、不登记执行、不查询执行结果；发起执行只发布
``TaskStarted``，其余交给执行器和结果子模块。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from stsd.shared.env_config import (
    InvalidEnvironmentConfig,
    ProjectEnvironments,
)
from stsd.shared.events import EventPublisher, TaskStarted

from ..command import (
    AddItems,
    CreateTask,
    GetTask,
    ListTasks,
    LockTask,
    RemoveItems,
    RenameTask,
    SetTaskEnvironment,
    StartTask,
)
from ..domain.errors import (
    EmptyTask,
    EnvironmentNotFound,
    InvalidArgument,
    ProjectVersionNotFound,
    RevisionNotFound,
    TaskNotFound,
    TaskNotLocked,
)
from ..domain.model import Status, Task, require_project_version
from ..ports import ProjectConfigLookup, ProjectVersionLookup
from . import views
from .unit_of_work import AbstractUnitOfWork


# ---------------------------------------------------------------------------
# 生命周期
# ---------------------------------------------------------------------------
def create_task(
    uow: AbstractUnitOfWork,
    project_versions: ProjectVersionLookup,
    command: CreateTask,
) -> views.CreateTaskResult:
    """创建 DRAFT 任务；先向 Access 确认项目版本存在。"""

    project_version = require_project_version(command.project_version)
    if not project_versions.project_version_exists(
        command.project_id, project_version
    ):
        raise ProjectVersionNotFound(command.project_id, project_version)

    task = Task.create(
        command.project_id,
        project_version,
        command.title,
        env_id=command.env_id,
        source_task_id=command.source_task_id,
        source_run_id=command.source_run_id,
    )
    with uow:
        if task.source_task_id is not None:
            source = uow.tasks.get(task.source_task_id)
            if source is None:
                raise TaskNotFound(task.source_task_id)
        uow.tasks.save(task)
        uow.commit()
    return views.CreateTaskResult(
        task_id=task.task_id, status=task.status.value
    )


def rename_task(
    uow: AbstractUnitOfWork, command: RenameTask
) -> views.RenameTaskResult:
    """标题是元数据：锁定后仍可改，不影响 ``rev``。"""

    with uow:
        task = _require_task(uow, command.task_id)
        task.rename(command.title)
        uow.tasks.save(task)
        uow.commit()
        return views.RenameTaskResult(
            task_id=task.task_id, title=task.title, rev=task.rev
        )


def lock_task(
    uow: AbstractUnitOfWork,
    project_configs: ProjectConfigLookup,
    command: LockTask,
) -> views.LockTaskResult:
    """锁定任务：校验环境并把完整环境配置副本冻结到任务上。"""

    with uow:
        task = _require_task(uow, command.task_id)
        task.ensure_draft("task is already locked")
        if not task.items:
            raise EmptyTask(task_id=task.task_id)

        refs = [item.key for item in task.items]
        frozen = uow.testpoints.frozen_refs(task.project_id, refs)
        for testpoint_id, revision_ver in refs:
            if (testpoint_id, revision_ver) not in frozen:
                raise RevisionNotFound(testpoint_id, revision_ver)

        raw_config = project_configs.get_web_config(task.project_id)
        if raw_config is None:
            raise EnvironmentNotFound(
                task.project_id, task.env_id or "default"
            )
        try:
            environments = ProjectEnvironments.from_dict(raw_config)
        except InvalidEnvironmentConfig as exc:
            raise EnvironmentNotFound(
                task.project_id, task.env_id or "default"
            ) from exc
        environment = environments.resolve(task.env_id)
        if environment is None:
            raise EnvironmentNotFound(
                task.project_id, task.env_id or "default"
            )

        task.lock(
            env_id=environment.id,
            config_snapshot=environment.to_dict(),
        )
        uow.tasks.save(task)
        uow.commit()
        return views.LockTaskResult(
            task_id=task.task_id,
            status=task.status.value,
            item_count=task.item_count,
        )


def set_task_environment(
    uow: AbstractUnitOfWork, command: SetTaskEnvironment
) -> views.SetTaskEnvironmentResult:
    """草稿阶段选择或更换任务使用的环境配置。"""

    with uow:
        task = _require_task(uow, command.task_id)
        task.set_environment(command.env_id)
        uow.tasks.save(task)
        uow.commit()
        return views.SetTaskEnvironmentResult(
            task_id=task.task_id,
            env_id=task.env_id,
            rev=task.rev,
        )


def start_task(
    uow: AbstractUnitOfWork,
    publisher: EventPublisher,
    command: StartTask,
) -> views.StartTaskResult:
    """请求执行已锁定任务；只发布事件，不登记、不等待结果。"""

    actor_id = _normalize_actor(command.actor_id)
    with uow:
        task = _require_task(uow, command.task_id)
        if task.status is not Status.LOCKED:
            raise TaskNotLocked(task.task_id)
        task_id = task.task_id

    publisher.publish(TaskStarted(actor_id=actor_id, task_id=task_id))
    return views.StartTaskResult(task_id=task_id, status="STARTED")


# ---------------------------------------------------------------------------
# 编辑（仅 DRAFT）
# ---------------------------------------------------------------------------
def add_items(
    uow: AbstractUnitOfWork, command: AddItems
) -> views.AddItemsResult:
    """批量加入测试点。

    ``pin_versions`` 按 ``{testpoint_id: revision_ver}`` 指定要加入的已冻结
    修订；未指定的测试点解析到当前最新已冻结修订。
    """

    ids = _normalize_ids(command.testpoint_ids)
    pins = _normalize_pins(command.pin_versions)

    with uow:
        task = _require_task(uow, command.task_id)
        task.ensure_draft()

        existing = {item.testpoint_id for item in task.items}
        unpinned = [testpoint_id for testpoint_id in ids if testpoint_id not in pins]
        latest = uow.testpoints.latest_frozen_details(
            task.project_id, unpinned
        )
        pinned_refs = [
            (testpoint_id, pins[testpoint_id])
            for testpoint_id in ids
            if testpoint_id in pins
        ]
        pinned = (
            uow.testpoints.frozen_details(task.project_id, pinned_refs)
            if pinned_refs
            else {}
        )

        accepted: list[tuple[str, int, str]] = []
        rejected: list[views.RejectedItem] = []
        seen: set[str] = set()
        for testpoint_id in ids:
            if testpoint_id in seen or testpoint_id in existing:
                rejected.append(
                    views.RejectedItem(testpoint_id, "DUPLICATE")
                )
            elif testpoint_id in pins:
                frozen = pinned.get((testpoint_id, pins[testpoint_id]))
                if frozen is None:
                    rejected.append(
                        views.RejectedItem(
                            testpoint_id, "REVISION_NOT_FOUND"
                        )
                    )
                else:
                    accepted.append(
                        (testpoint_id, frozen.revision_ver, frozen.name)
                    )
            elif testpoint_id not in latest:
                rejected.append(
                    views.RejectedItem(testpoint_id, "NOT_FOUND")
                )
            else:
                frozen = latest[testpoint_id]
                accepted.append(
                    (testpoint_id, frozen.revision_ver, frozen.name)
                )
            seen.add(testpoint_id)

        added = task.add_items(accepted) if accepted else []
        if added:
            uow.tasks.save(task)
            uow.commit()

        return views.AddItemsResult(
            task_id=task.task_id,
            rev=task.rev,
            added=tuple(views.item_view(item) for item in added),
            rejected=tuple(rejected),
        )


def remove_items(
    uow: AbstractUnitOfWork, command: RemoveItems
) -> views.RemoveItemsResult:
    """按 ``testpoint_id`` 删除；真实删除的进 removed，其余进 not_found。"""

    ids = _normalize_ids(command.testpoint_ids)

    with uow:
        task = _require_task(uow, command.task_id)
        task.ensure_draft()

        existing = {item.testpoint_id for item in task.items}
        removed = task.remove_items(ids)
        not_found = [
            testpoint_id
            for testpoint_id in dict.fromkeys(ids)
            if testpoint_id not in existing
        ]

        if removed:
            uow.tasks.save(task)
            uow.commit()

        return views.RemoveItemsResult(
            task_id=task.task_id,
            rev=task.rev,
            removed=tuple(removed),
            not_found=tuple(not_found),
        )


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------
def get_task(
    uow: AbstractUnitOfWork, command: GetTask
) -> views.TaskView:
    """读取任务冻结的内容。"""

    with uow:
        return views.detail(_require_task(uow, command.task_id))


def list_tasks(
    uow: AbstractUnitOfWork, command: ListTasks
) -> list[views.TaskSummary]:
    """按创建时间列出当前项目的任务摘要。"""

    with uow:
        return [views.summary(task) for task in uow.tasks.list_all()]


def get_task_detail(
    uow: AbstractUnitOfWork, task_id: str
) -> views.TaskView | None:
    """按 ``task_id`` 读取任务；不存在返回 None。

    这是跨模块只读端口的入口：不带项目过滤，任务 id 全局唯一；对应 UoW
    不绑定项目，只允许读。
    """

    with uow:
        task = uow.tasks.get(task_id)
        return None if task is None else views.detail(task)


# ---------------------------------------------------------------------------
# 内部
# ---------------------------------------------------------------------------
def _require_task(uow: AbstractUnitOfWork, task_id: str) -> Task:
    task = uow.tasks.get(task_id)
    if task is None:
        raise TaskNotFound(task_id)
    return task


def _normalize_ids(
    testpoint_ids: Sequence[str] | str,
) -> list[str]:
    raw = (
        [testpoint_ids]
        if isinstance(testpoint_ids, str)
        else list(testpoint_ids)
    )
    ids: list[str] = []
    for testpoint_id in raw:
        if not isinstance(testpoint_id, str) or not testpoint_id.strip():
            raise InvalidArgument("testpoint_id 必须是非空字符串")
        ids.append(testpoint_id)
    return ids


def _normalize_pins(
    pin_versions: Mapping[str, int] | None,
) -> dict[str, int]:
    if pin_versions is None:
        return {}
    if not isinstance(pin_versions, Mapping):
        raise InvalidArgument(
            "pin_versions 必须是 {testpoint_id: revision_ver}"
        )
    pins: dict[str, int] = {}
    for testpoint_id, revision_ver in pin_versions.items():
        if not isinstance(testpoint_id, str) or not testpoint_id.strip():
            raise InvalidArgument("pin_versions 的键必须是非空 testpoint_id")
        if (
            isinstance(revision_ver, bool)
            or not isinstance(revision_ver, int)
            or revision_ver < 1
        ):
            raise InvalidArgument("pin_versions 的值必须是正整数修订号")
        pins[testpoint_id] = revision_ver
    return pins


def _normalize_actor(actor_id: object) -> str:
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise InvalidArgument("actor_id 必须是非空字符串")
    return actor_id
