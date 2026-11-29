"""应用层（Service Layer）：一个函数就是一个业务用例。

- 服务函数无状态，只负责开事务、取聚合、调用领域规则、写回；
- 实体自己的规则在 ``domain/model.py``；
- 需要查仓储/端口才能判断的跨聚合规则（目标版本下是否还有适用版本、
  同版本内容指纹是否漂移）留在这一层；
- 仓储与外部端口都从 ``uow`` 上取，测试可以整体替换。

返回值为读模型（``service_layer/views.py`` 中的 frozen dataclass）；写操作
返回结构化结果而不是只给成功/失败，让 LLM 与人工看到同样的反馈。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import timezone
from typing import Any

from ..domain.model import (
    CopyMode,
    Planning,
    Status,
    Task,
    TestPointRef,
    new_execution_id,
    validate_project_version,
)
from ..domain.hashing import compute_testpoint_content_hash
from ..domain.errors import (
    ErrorCode,
    EmptyPlan,
    InvalidArgument,
    TaskLocked,
    TaskNotFound,
    TaskNotLocked,
    ProjectVersionNotFound,
    TaskBusy,
    PlanningError,
    rejection,
)
from ..ports import ExecutionLedgerPort, ProjectVersionLookup
from . import views
from .unit_of_work import AbstractUnitOfWork
from ..command import (
    AddItems,
    CopyTask,
    CreateTask,
    ExportTestPoints,
    GetTask,
    ListTasks,
    LockTask,
    PreviewTask,
    RemoveItems,
    RenameTask,
    StartTask,
)
from stsd.shared.events import EventPublisher
from stsd.task.events import TaskStarted

logger = logging.getLogger(__name__)

# 派生执行状态的默认值：任务还没有任何执行记录。
EXEC_NOT_RUN = "NOT_RUN"


# ===========================================================================
# 生命周期
# ===========================================================================
def create_task(
    uow: AbstractUnitOfWork,
    project_versions: ProjectVersionLookup,
    command: CreateTask,
) -> views.CreateTaskResult:
    """创建 DRAFT 清单；先向 Access 确认项目版本存在。"""

    project_version = validate_project_version(command.project_version)

    with uow:
        _require_project_version(
            project_versions, uow.tasks.proj_id, project_version
        )
        task = Task.create(
            uow.tasks.proj_id, project_version, command.task_title
        )
        planning = Planning.create(task.task_id)
        uow.tasks.save(task)
        uow.plans.save(planning)
        uow.commit()
        return views.CreateTaskResult(
            task_id=task.task_id,
            status=Status.DRAFT.value,
        )


def copy_task(
    uow: AbstractUnitOfWork,
    project_versions: ProjectVersionLookup,
    command: CopyTask,
) -> views.CopyTaskResult:
    """从已有清单复制一份新草稿。

    RERESOLVE 在复制这一刻按新项目版本重新解析；PINNED 保留来源引用。
    新项目版本同样要先向 Access 确认存在。
    """

    project_version = validate_project_version(command.project_version)
    copy_mode = _normalize_mode(command.mode)

    with uow:
        _require_project_version(
            project_versions, uow.tasks.proj_id, project_version
        )
        source_task = _require_task(
            uow, command.source_task_id, for_update=True
        )
        source_plan = _require_planning(
            uow, command.source_task_id, for_update=True
        )
        accepted, rejected, warnings = _copy_refs(
            uow, source_task, source_plan, project_version, copy_mode
        )

        # 复制只包含 Task 元数据与 Planning；执行记录不复制。
        task = Task.create(
            uow.tasks.proj_id,
            project_version,
            source_task.task_title,
            source_task_id=source_task.task_id,
            copy_mode=copy_mode,
        )
        planning = Planning.create(
            task.task_id,
            testpoint_refs=accepted,
        )
        uow.tasks.save(task)
        uow.plans.save(planning)
        uow.commit()

        return views.CopyTaskResult(
            task_id=task.task_id,
            status=Status.DRAFT.value,
            source_task_id=source_task.task_id,
            mode=copy_mode.value,
            item_count=len(accepted),
            rejected=tuple(rejected),
            warnings=tuple(warnings),
        )


def lock_task(
    uow: AbstractUnitOfWork, command: LockTask
) -> views.LockTaskResult:
    """锁定清单：校验 DRAFT、非空、引用可查且内容指纹未漂移。"""

    task_id = command.task_id
    with uow:
        task = _require_task(uow, task_id, for_update=True)
        planning = _require_planning(uow, task_id, for_update=True)
        if not planning.is_editable:
            raise TaskLocked(
                "清单已锁定，不能重复锁定", task_id=task_id
            )
        if not planning.items:
            raise EmptyPlan(task_id=task_id)

        items = planning.items
        refs = [item.revision_key for item in items]
        version_map = uow.testpoints.get_revisions(refs)

        missing: list[dict[str, Any]] = []
        changed: list[dict[str, Any]] = []
        for item in items:
            found = version_map.get(item.revision_key)
            if found is None:
                missing.append(
                    {
                        "testpoint_id": item.testpoint_id,
                        "revision_ver": item.revision_ver,
                        "code": ErrorCode.REVISION_NOT_FOUND.value,
                    }
                )
                continue
            current_hash = _payload_hash(
                uow, item.testpoint_id, item.revision_ver
            )
            if current_hash is None:
                missing.append(
                    {
                        "testpoint_id": item.testpoint_id,
                        "revision_ver": item.revision_ver,
                        "code": ErrorCode.REVISION_NOT_FOUND.value,
                    }
                )
            elif current_hash != item.content_hash:
                # 已发布版本应当永久只读；同版本指纹变化说明前提被破坏
                changed.append(
                    {
                        "testpoint_id": item.testpoint_id,
                        "revision_ver": item.revision_ver,
                        "stored_content_hash": item.content_hash,
                        "current_content_hash": current_hash,
                    }
                )

        if missing:
            raise PlanningError(
                ErrorCode.REVISION_NOT_FOUND,
                "清单中存在用例库已找不到的修订，不能锁定",
                task_id=task_id,
                details={"items": missing},
            )
        if changed:
            raise PlanningError(
                ErrorCode.TESTPOINT_CONTENT_CHANGED,
                "同修订内容指纹发生变化（违反已发布修订只读前提），不能锁定",
                task_id=task_id,
                details={"items": changed},
            )

        content_hash = planning.lock(task.project_version)
        task.touch()
        uow.tasks.save(task)
        uow.plans.save(planning)
        uow.commit()

        return views.LockTaskResult(
            task_id=task_id,
            content_hash=content_hash,
            item_count=len(items),
        )


def start_task(
    uow: AbstractUnitOfWork,
    ledger: ExecutionLedgerPort,
    publisher: EventPublisher,
    command: StartTask,
) -> views.StartTaskResult:
    """请求执行一份锁定清单：先登记 RUNNING，再发布 ``TaskStarted``。

    步骤与顺序不能颠倒：

    1. 读清单，校验 ``LOCKED``（只读事务，读完即释放）；
    2. 生成 ``execution_id`` 并 ``ledger.reserve``；
    3. ``reserve`` 失败说明同一任务已有执行在进行中，抛 ``TaskBusy``；
    4. 只有登记成功才发布事件，避免执行器跑一个不存在的 execution。

    返回的 ``run_id`` 就是 ``execution_id``；前端可以直接轮询这一条记录，
    不需要再靠“等一条新记录出现”。
    """

    execution_id = new_execution_id()

    with uow:
        task = _require_task(uow, command.task_id)
        planning = _require_planning(uow, command.task_id)
        if planning.status is not Status.LOCKED:
            raise TaskNotLocked(command.task_id)
        task_id = task.task_id
        proj_id = task.proj_id
        plan_rev = planning.rev
        content_hash = planning.content_hash
        project_version = task.project_version
        item_count = planning.item_count

    reserved = ledger.reserve(
        execution_id=execution_id,
        project_id=proj_id,
        task_id=task_id,
        plan_rev=plan_rev,
        content_hash=content_hash,
        project_version=project_version,
        kind=command.kind,
        environment_name=command.environment_name,
        base_url=command.base_url,
        timeout_seconds=command.timeout_seconds,
        source_run_id=command.source_run_id,
        total_items=item_count,
    )
    if not reserved:
        raise TaskBusy(
            task_id,
            details=ledger.active_execution(proj_id, task_id),
        )

    publisher.publish(
        TaskStarted(
            execution_id=execution_id,
            project_id=proj_id,
            task_id=task_id,
            environment_name=command.environment_name,
            base_url=command.base_url,
            headers=dict(command.headers),
            variables=dict(command.variables),
            timeout_seconds=command.timeout_seconds,
            kind=command.kind,
            source_run_id=command.source_run_id,
        )
    )
    # 事件已经发出；标记失败只影响清理线程对“是否卡住”的判断，
    # 不能反过来中止这次执行。
    try:
        ledger.mark_dispatched(proj_id, execution_id)
    except Exception:
        logger.exception("mark_dispatched 失败: %s", execution_id)

    return views.StartTaskResult(
        task_id=task_id,
        run_id=execution_id,
        status="STARTED",
    )


# ===========================================================================
# 编辑（仅 DRAFT）
# ===========================================================================
def add_items(
    uow: AbstractUnitOfWork, command: AddItems
) -> views.AddItemsResult:
    """批量加入测试点；条目级失败进 rejected，不中断整批。

    ``pin_versions`` 可选指定修订号；修订号在用例库中全局唯一。
    """

    task_id = command.task_id
    ids = _normalize_ids(command.testpoint_ids)
    pins = _normalize_pins(command.pin_versions)

    with uow:
        task = _require_task(uow, task_id)
        planning = _require_planning(uow, task_id, for_update=True)
        planning.ensure_draft()

        accepted, rejected, warnings = _collect_new_refs(
            uow, planning, ids, pins, task.project_version
        )
        if accepted:
            planning.add_testpoint_refs(accepted)
            uow.plans.save(planning)
            uow.commit()

        return views.AddItemsResult(
            task_id=task_id,
            rev=planning.rev,
            added=tuple(accepted),
            rejected=tuple(rejected),
            warnings=tuple(warnings),
        )


def remove_items(
    uow: AbstractUnitOfWork, command: RemoveItems
) -> views.RemoveItemsResult:
    """按 testpoint_id 删除；真实删除的进 removed，其余进 not_found。"""

    task_id = command.task_id
    ids = _normalize_ids(command.testpoint_ids)

    with uow:
        planning = _require_planning(uow, task_id, for_update=True)
        planning.ensure_draft()

        existing = {item.testpoint_id for item in planning.items}
        removed = planning.remove_testpoint_refs(ids)
        not_found = [
            testpoint_id for testpoint_id in dict.fromkeys(ids) if testpoint_id not in existing
        ]

        if removed:
            uow.plans.save(planning)
            uow.commit()

        return views.RemoveItemsResult(
            task_id=task_id,
            rev=planning.rev,
            removed=tuple(removed),
            not_found=tuple(not_found),
        )


def rename_task(
    uow: AbstractUnitOfWork, command: RenameTask
) -> views.RenameTaskResult:
    """元数据修改：锁定后仍可改，且不影响 content_hash / rev。"""

    task_id = command.task_id
    with uow:
        task = _require_task(uow, task_id, for_update=True)
        task.rename(command.task_title)
        uow.tasks.save(task)
        uow.commit()
        return views.RenameTaskResult(
            task_id=task_id,
            task_title=task.task_title,
        )


# ===========================================================================
# 读取
# ===========================================================================
def get_task(
    uow: AbstractUnitOfWork, command: GetTask
) -> views.TaskDetail:
    """只读接口：返回清单冻结的内容，不做版本解析。

    条目的权威版本始终是 testpoint_ref 里的 (testpoint_id, revision_ver)；
    “当前最新已冻结修订”只在 preview 的诊断里出现，不写回清单。
    """

    with uow:
        task = _require_task(uow, command.task_id)
        planning = _require_planning(uow, command.task_id)
        item_views, _, _ = views.project_items(
            planning,
            planning.items,
            uow.testpoints,
            uow.history,
            project_id=task.proj_id,
            project_version=task.project_version,
            diagnostic=False,
            resolve=False,
        )
        result = {
            **task.to_dict(),
            **planning.to_dict(),
            "item_count": planning.item_count,
            "items": item_views,
        }
        result["updated_at"] = _latest_updated_at(task, planning)
        _attach_execution_status(uow, result, item_views)
        return views.TaskDetail.from_dict(result)


def preview_task(
    uow: AbstractUnitOfWork, command: PreviewTask
) -> views.TaskPreview:
    """只报告问题、不拦截；拦截留给 lock_task。无副作用，可反复调用。"""

    view = command.view
    page = command.page
    page_size = command.page_size
    if view not in ("full", "summary"):
        raise InvalidArgument("view 只能是 full 或 summary")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise InvalidArgument("page 必须是 >= 1 的整数")
    if page_size is not None and (
        isinstance(page_size, bool)
        or not isinstance(page_size, int)
        or page_size < 1
    ):
        raise InvalidArgument("page_size 必须是 >= 1 的整数")

    with uow:
        task = _require_task(uow, command.task_id)
        planning = _require_planning(uow, command.task_id)
        items = planning.items
        item_views, diagnostics, durations = views.project_items(
            planning,
            items,
            uow.testpoints,
            uow.history,
            project_id=task.proj_id,
            project_version=task.project_version,
            diagnostic=True,
            resolve=True,
        )

        if not items:
            diagnostics["errors"].insert(
                0,
                {
                    "code": ErrorCode.EMPTY_PLAN.value,
                    "testpoint_id": None,
                    "message": "空清单不允许锁定",
                },
            )

        result: dict[str, Any] = {
            "task_id": task.task_id,
            "status": planning.status.value,
            "project_version": task.project_version,
            "task_title": task.task_title,
            "rev": planning.rev,
            "summary": views.summarize(items, durations),
            "diagnostics": diagnostics,
        }

        if view == "summary":
            return views.TaskPreview.from_dict(result)

        start = (page - 1) * page_size if page_size else 0
        page_items = item_views[start : start + page_size] if page_size else item_views
        result.update(
            {
                "page": page,
                "page_size": page_size,
                "items": page_items,
            }
        )
        return views.TaskPreview.from_dict(result)


def list_tasks(
    uow: AbstractUnitOfWork, command: ListTasks
) -> list[views.TaskSummary]:
    """列出当前项目的清单摘要。

    ``status`` 过滤计划状态（DRAFT/LOCKED）；``exec_status`` 过滤**派生**的
    执行状态（NOT_RUN / RUNNING / SUCCEEDED / FAILED / ABORTED）。执行状态
    不在清单表里存列，而是每次读取时由执行记录算出来。
    """

    plan_filter = str(command.status).upper() if command.status else None
    exec_filter = str(command.exec_status).upper() if command.exec_status else None

    with uow:
        tasks = uow.tasks.list_all()
        plannings = {
            planning.task_id: planning
            for planning in uow.plans.list_all()
        }
        rows = []
        for task in tasks:
            planning = plannings.get(task.task_id)
            if planning is None:
                continue
            row = {**task.to_dict(), **planning.to_dict()}
            row["updated_at"] = _latest_updated_at(task, planning)
            rows.append(row)

        statuses: dict[str, str] = {}
        successes: dict[str, str] = {}
        if uow.executions is not None and rows:
            ids = [str(row["task_id"]) for row in rows]
            statuses = uow.executions.task_statuses(
                command.project_id, ids
            )
            successes = uow.executions.task_successes(
                command.project_id, ids
            )
        for row in rows:
            key = str(row["task_id"])
            row["exec_status"] = statuses.get(key, EXEC_NOT_RUN)
            row["last_success_at"] = successes.get(key)

        if plan_filter is not None:
            rows = [row for row in rows if row["status"] == plan_filter]
        if exec_filter is not None:
            rows = [row for row in rows if row["exec_status"] == exec_filter]
        return [views.TaskSummary.from_dict(row) for row in rows]


# ===========================================================================
# 与执行器协作：把锁定清单导出为 TestCase JSON（可选能力）
# ===========================================================================
def export_testpoints(
    uow: AbstractUnitOfWork, command: ExportTestPoints
) -> list[Any]:
    """按 seq 顺序返回测试点实现正文，可直接交给执行器。

    只要求锁定清单：状态一旦 LOCKED，条目与指纹都不会再变，
    执行的就是被审核过的那一份内容。
    """

    task_id = command.task_id
    with uow:
        planning = _require_planning(uow, task_id)
        if planning.status is not Status.LOCKED:
            raise TaskNotLocked(task_id)

        payloads: list[Any] = []
        missing: list[dict[str, Any]] = []
        for item in planning.items:
            payload = uow.testpoints.get_testpoint_payload(
                item.testpoint_id, item.revision_ver
            )
            if payload is None:
                missing.append(
                    {
                        "testpoint_id": item.testpoint_id,
                        "revision_ver": item.revision_ver,
                    }
                )
            else:
                payloads.append(payload)

        if missing:
            raise PlanningError(
                ErrorCode.REVISION_NOT_FOUND,
                "清单中部分测试点在用例库适配器里没有正文，无法导出",
                task_id=task_id,
                details={"items": missing},
            )
        return payloads


# ===========================================================================
# 内部：跨聚合规则与参数规范化
# ===========================================================================
def _copy_refs(
    uow: AbstractUnitOfWork,
    source_task: Task,
    source_plan: Planning,
    project_version: str,
    copy_mode: CopyMode,
) -> tuple[list[TestPointRef], list[dict[str, str]], list[dict[str, str]]]:
    """复制时把来源条目转换成新草稿的引用。

    RERESOLVE 必须在复制这一刻完成解析并写入草稿，不能推迟到锁定：
    否则人工审核看到的是版本 4，锁定后变成版本 6。
    """

    accepted: list[TestPointRef] = []
    rejected: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    source_items = source_plan.items

    if copy_mode is CopyMode.RERESOLVE:
        ids = [item.testpoint_id for item in source_items]
        outcomes = uow.testpoints.resolve_revisions(ids, project_version)
        for item in source_items:
            outcome = outcomes.get(item.testpoint_id)
            if outcome is None or not outcome.ok:
                code = (
                    outcome.code
                    if outcome is not None
                    else ErrorCode.TESTPOINT_NOT_FOUND.value
                )
                rejected.append(rejection(item.testpoint_id, code))
            else:
                revision = outcome.revision
                content_hash = _payload_hash(
                    uow, item.testpoint_id, revision.revision_ver
                )
                if content_hash is None:
                    rejected.append(
                        rejection(
                            item.testpoint_id,
                            ErrorCode.REVISION_NOT_FOUND.value,
                        )
                    )
                    continue
                accepted.append(
                    TestPointRef(
                        testpoint_id=item.testpoint_id,
                        revision_ver=revision.revision_ver,
                        content_hash=content_hash,
                        pinned=False,
                        title=revision.title,
                    )
                )
        return accepted, rejected, warnings

    refs = [item.revision_key for item in source_items]
    version_map = uow.testpoints.get_revisions(refs)
    for item in source_items:
        found = version_map.get(item.revision_key)
        if found is None:
            rejected.append(
                rejection(item.testpoint_id, ErrorCode.REVISION_NOT_FOUND.value)
            )
            continue
        content_hash = _payload_hash(
            uow, item.testpoint_id, item.revision_ver
        )
        if content_hash is None:
            rejected.append(
                rejection(item.testpoint_id, ErrorCode.REVISION_NOT_FOUND.value)
            )
            continue
        accepted.append(
            TestPointRef(
                testpoint_id=item.testpoint_id,
                revision_ver=item.revision_ver,
                content_hash=content_hash,
                pinned=True,
                title=found.title,
            )
        )

    if project_version != source_task.project_version:
        warnings.append(
            {
                "code": "PROJECT_VERSION_CHANGED",
                "message": (
                    "PINNED 复制保留了原修订，但项目版本与来源清单不同；"
                    "请确认这是有意为之"
                ),
            }
        )
    return accepted, rejected, warnings


def _collect_new_refs(
    uow: AbstractUnitOfWork,
    planning: Planning,
    ids: list[str],
    pins: dict[str, int],
    project_version: str,
) -> tuple[list[TestPointRef], list[dict[str, str]], list[dict[str, str]]]:
    """逐条判断能否加入；失败的放进 rejected，不抛异常。"""

    existing = {item.testpoint_id for item in planning.items}
    briefs = uow.testpoints.get_testpoint_briefs(ids) if ids else {}
    resolve_ids = [
        testpoint_id for testpoint_id in ids if testpoint_id not in existing and testpoint_id not in pins
    ]
    outcomes = (
        uow.testpoints.resolve_revisions(
            resolve_ids, project_version
        )
        if resolve_ids
        else {}
    )
    pin_refs = [
        (testpoint_id, pins[testpoint_id])
        for testpoint_id in ids
        if testpoint_id not in existing and testpoint_id in pins
    ]
    pinned_revisions = (
        uow.testpoints.get_revisions(pin_refs) if pin_refs else {}
    )

    accepted: list[TestPointRef] = []
    rejected: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    seen: set[str] = set()

    for testpoint_id in ids:
        if testpoint_id in seen or testpoint_id in existing:
            rejected.append(rejection(testpoint_id, ErrorCode.DUPLICATE.value))
        elif testpoint_id not in briefs:
            rejected.append(rejection(testpoint_id, ErrorCode.TESTPOINT_NOT_FOUND.value))
        elif testpoint_id in pins:
            found = pinned_revisions.get((testpoint_id, pins[testpoint_id]))
            if found is None:
                rejected.append(
                    rejection(
                        testpoint_id,
                        ErrorCode.REVISION_NOT_FOUND.value,
                        f"指定修订 r{pins[testpoint_id]} 不存在",
                    )
                )
            else:
                content_hash = _payload_hash(
                    uow, testpoint_id, found.revision_ver
                )
                if content_hash is None:
                    rejected.append(
                        rejection(
                            testpoint_id,
                            ErrorCode.REVISION_NOT_FOUND.value,
                        )
                    )
                else:
                    accepted.append(
                        TestPointRef(
                            testpoint_id=testpoint_id,
                            revision_ver=found.revision_ver,
                            content_hash=content_hash,
                            pinned=True,
                            title=found.title,
                        )
                    )
        else:
            outcome = outcomes.get(testpoint_id)
            if outcome is None or not outcome.ok:
                code = (
                    outcome.code
                    if outcome is not None
                    else ErrorCode.TESTPOINT_NOT_FOUND.value
                )
                rejected.append(rejection(testpoint_id, code))
            else:
                revision = outcome.revision
                content_hash = _payload_hash(
                    uow, testpoint_id, revision.revision_ver
                )
                if content_hash is None:
                    rejected.append(
                        rejection(
                            testpoint_id,
                            ErrorCode.REVISION_NOT_FOUND.value,
                        )
                    )
                else:
                    accepted.append(
                        TestPointRef(
                            testpoint_id=testpoint_id,
                            revision_ver=revision.revision_ver,
                            content_hash=content_hash,
                            pinned=False,
                            title=revision.title,
                        )
                    )
        seen.add(testpoint_id)

    return accepted, rejected, warnings


def _attach_execution_status(
    uow: AbstractUnitOfWork,
    result: dict[str, Any],
    item_views: list[dict[str, Any]],
) -> None:
    """把派生执行状态挂到清单读模型上；缺失端口时显示 NOT_RUN。

    任务级 = 最近一条 run 的 status；条目级 = 本任务内最近一次已完成的
    条目结果。两者都不写入清单表，每次读取时计算。
    """

    task_id = str(result["task_id"])
    project_id = str(result["proj_id"])
    if uow.executions is None:
        result["exec_status"] = EXEC_NOT_RUN
        result["last_success_at"] = None
        return

    statuses = uow.executions.task_statuses(project_id, [task_id])
    successes = uow.executions.task_successes(project_id, [task_id])
    result["exec_status"] = statuses.get(task_id, EXEC_NOT_RUN)
    result["last_success_at"] = successes.get(task_id)

    revisions = {
        str(view["testpoint_ref"]["testpoint_id"]): int(
            view["testpoint_ref"]["revision_ver"]
        )
        for view in item_views
    }
    if not revisions:
        return
    latest = uow.executions.latest_item_execrec(
        project_id, task_id, revisions
    )
    for view in item_views:
        item = latest.get(str(view["testpoint_ref"]["testpoint_id"]))
        if item is not None:
            view["last_run"] = {
                "status": item.status,
                "error_type": item.error_type,
                "run_at": item.run_at,
                "duration_ms": item.duration_ms,
                "last_success_at": item.last_success_at,
                "revision_ver": item.revision_ver,
                "content_hash": item.content_hash,
            }


def _latest_updated_at(task: Task, planning: Planning) -> str:
    """任务的 updated_at 取 Task 元数据与 Planning 状态的较新者。

    标题修改只动 Task，条目编辑/锁定只动 Planning；读模型必须反映最近一次改动，
    否则改名后 `updated_at` 会停留在计划上一次编辑的时间。
    """

    latest = max(task.updated_at, planning.updated_at)
    return latest.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _require_task(
    uow: AbstractUnitOfWork, task_id: str, *, for_update: bool = False
) -> Task:
    """取 Task 元数据；不存在统一翻译成 TaskNotFound。"""

    task = uow.tasks.get(task_id)
    if task is None:
        raise TaskNotFound(task_id)
    return task


def _require_planning(
    uow: AbstractUnitOfWork, task_id: str, *, for_update: bool = False
) -> Planning:
    """取 Planning；不存在统一翻译成 TaskNotFound。"""

    planning = (
        uow.plans.get_for_update(task_id)
        if for_update
        else uow.plans.get(task_id)
    )
    if planning is None:
        raise TaskNotFound(task_id)
    return planning


def _payload_hash(
    uow: AbstractUnitOfWork, testpoint_id: str, revision_ver: int
) -> str | None:
    """TaskList 自己计算内容指纹；用例库只提供实现正文。"""

    payload = uow.testpoints.get_testpoint_payload(testpoint_id, revision_ver)
    if payload is None:
        return None
    return compute_testpoint_content_hash(payload)


def _require_project_version(
    dep: ProjectVersionLookup, project_id: str, proj_ver: str
) -> None:
    """端口只读不可变事实；必须在写操作之前调用。"""

    if not dep.project_version_exists(project_id, proj_ver):
        raise ProjectVersionNotFound(project_id, proj_ver)


def _normalize_mode(mode: str | CopyMode) -> CopyMode:
    """复制模式只接受 RERESOLVE / PINNED，大小写不敏感。"""

    try:
        return CopyMode(str(mode).upper())
    except ValueError as exc:
        raise InvalidArgument(
            f"mode 只能是 RERESOLVE 或 PINNED，得到 {mode!r}"
        ) from exc


def _normalize_ids(testpoint_ids: Sequence[str] | str) -> list[str]:
    """允许单字符串或序列；拒绝空 id。"""

    raw = [testpoint_ids] if isinstance(testpoint_ids, str) else list(testpoint_ids)
    ids: list[str] = []
    for testpoint_id in raw:
        if not isinstance(testpoint_id, str) or not testpoint_id:
            raise InvalidArgument("testpoint_id 必须是非空字符串")
        ids.append(testpoint_id)
    return ids


def _normalize_pins(pin_versions: dict[str, int] | None) -> dict[str, int]:
    if pin_versions is None:
        return {}
    if not isinstance(pin_versions, dict):
        raise InvalidArgument("pin_versions 必须是 {testpoint_id: 修订号}")

    pins: dict[str, int] = {}
    for testpoint_id, value in pin_versions.items():
        if not isinstance(testpoint_id, str) or not testpoint_id:
            raise InvalidArgument("pin_versions 的键必须是非空字符串")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise InvalidArgument(
                f"pin_versions[{testpoint_id!r}] 的修订号必须 >= 1"
            )
        pins[testpoint_id] = value
    return pins
