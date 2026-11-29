"""读模型（read model）

这是 CQRS 思路的轻量版本：写模型是 ``Planning`` 聚合，读模型是这里的
frozen dataclass。投影只读、不写库，``preview`` 与 ``get_task`` 共用同一份
逻辑，避免两者慢慢漂移；以后换一种展示格式（HTTP/HTML/CLI 表格）也只需要
改这一处。

职责边界：
- 不做业务判断，不改变清单；
- 只调用端口取展示信息，并计算“当前处境”的 flags / diagnostics；
- 返回冻结的数据类，由入口层决定如何序列化。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from stsd.shared.task_contract import ItemLastResult

from ..domain.hashing import compute_testpoint_content_hash
from ..domain.model import Planning, PlanItem, TestPointRef
from ..domain.errors import ErrorCode, REJECT_MESSAGES
from ..ports import TestPointLibraryPort, DurationStat, RunHistoryPort


@dataclass(frozen=True)
class TaskSummary:
    task_id: str
    proj_id: str
    project_version: str
    task_title: str | None
    source_task_id: str | None
    copy_mode: str | None
    created_at: str
    updated_at: str
    status: str
    rev: int
    content_hash: str | None
    exec_status: str
    last_success_at: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskSummary":
        return cls(**{field: data.get(field) for field in cls.__dataclass_fields__})


@dataclass(frozen=True)
class TaskItemView:
    seq: int
    testpoint_ref: TestPointRef
    title: str
    last_run: ItemLastResult | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskItemView":
        ref = data["testpoint_ref"]
        last = data.get("last_run")
        return cls(
            seq=int(data["seq"]),
            testpoint_ref=TestPointRef(
                testpoint_id=str(ref["testpoint_id"]),
                revision_ver=int(ref["revision_ver"]),
                content_hash=str(ref["content_hash"]),
                pinned=bool(ref.get("pinned", False)),
                title=ref.get("title"),
            ),
            title=str(data.get("title") or ""),
            last_run=ItemLastResult(**last) if last else None,
        )


@dataclass(frozen=True)
class TaskDetail(TaskSummary):
    item_count: int = 0
    items: tuple[TaskItemView, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskDetail":
        summary = TaskSummary.from_dict(data)
        items = tuple(
            TaskItemView.from_dict(item) for item in data.get("items", ())
        )
        return cls(
            **{
                field: getattr(summary, field)
                for field in TaskSummary.__dataclass_fields__
            },
            item_count=int(data.get("item_count", len(items))),
            items=items,
        )


@dataclass(frozen=True)
class PreviewLastRun:
    revision_ver: int
    content_hash: str | None
    project_version: str | None
    status: str
    run_at: str
    stale: bool
    version_mismatch: bool


@dataclass(frozen=True)
class PreviewItem:
    seq: int
    testpoint_ref: TestPointRef
    title: str
    latest_frozen_revision: int | None
    last_run: PreviewLastRun | None
    duration_median_ms: float | None
    flags: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PreviewItem":
        ref = data["testpoint_ref"]
        last = data.get("last_run")
        return cls(
            seq=int(data["seq"]),
            testpoint_ref=TestPointRef(
                testpoint_id=str(ref["testpoint_id"]),
                revision_ver=int(ref["revision_ver"]),
                content_hash=str(ref["content_hash"]),
                pinned=bool(ref.get("pinned", False)),
                title=ref.get("title"),
            ),
            title=str(data.get("title") or ""),
            latest_frozen_revision=data.get("latest_frozen_revision"),
            last_run=PreviewLastRun(**last) if last else None,
            duration_median_ms=data.get("duration_median_ms"),
            flags=tuple(data.get("flags", ())),
        )


@dataclass(frozen=True)
class PreviewSummary:
    item_count: int
    est_total_sec: float
    duration_unknown_count: int


@dataclass(frozen=True)
class PreviewDiagnostics:
    errors: tuple[dict[str, Any], ...] = ()
    warnings: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class TaskPreview:
    task_id: str
    status: str
    project_version: str
    task_title: str | None
    rev: int
    summary: PreviewSummary
    diagnostics: PreviewDiagnostics
    page: int | None = None
    page_size: int | None = None
    items: tuple[PreviewItem, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskPreview":
        summary = data["summary"]
        diagnostics = data.get("diagnostics", {})
        return cls(
            task_id=str(data["task_id"]),
            status=str(data["status"]),
            project_version=str(data["project_version"]),
            task_title=data.get("task_title"),
            rev=int(data["rev"]),
            summary=PreviewSummary(
                item_count=int(summary["item_count"]),
                est_total_sec=float(summary["est_total_sec"]),
                duration_unknown_count=int(
                    summary["duration_unknown_count"]
                ),
            ),
            diagnostics=PreviewDiagnostics(
                errors=tuple(diagnostics.get("errors", ())),
                warnings=tuple(diagnostics.get("warnings", ())),
            ),
            page=data.get("page"),
            page_size=data.get("page_size"),
            items=tuple(
                PreviewItem.from_dict(item) for item in data.get("items", ())
            ),
        )


# ---------------------------------------------------------------------------
# 写操作回执
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CreateTaskResult:
    task_id: str
    status: str


@dataclass(frozen=True)
class CopyTaskResult:
    task_id: str
    status: str
    source_task_id: str
    mode: str
    item_count: int
    rejected: tuple[dict[str, Any], ...] = ()
    warnings: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class LockTaskResult:
    task_id: str
    content_hash: str
    item_count: int


@dataclass(frozen=True)
class StartTaskResult:
    task_id: str
    run_id: str
    status: str


@dataclass(frozen=True)
class AddItemsResult:
    task_id: str
    rev: int
    added: tuple[TestPointRef, ...] = ()
    rejected: tuple[dict[str, Any], ...] = ()
    warnings: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class RemoveItemsResult:
    task_id: str
    rev: int
    removed: tuple[str, ...] = ()
    not_found: tuple[str, ...] = ()


@dataclass(frozen=True)
class RenameTaskResult:
    task_id: str
    task_title: str | None


# 提示 flag（读取时计算，不入库）
FLAG_PINNED = "PINNED"
FLAG_SUPERSEDED = "SUPERSEDED"
FLAG_STALE = "STALE_EXPERIENCE"
FLAG_DURATION_UNKNOWN = "DURATION_UNKNOWN"
FLAG_CONTENT_CHANGED = "TESTPOINT_CONTENT_CHANGED"
FLAG_REVISION_MISSING = "REVISION_NOT_FOUND"


def project_items(
    planning: Planning,
    items: Sequence[PlanItem],
    testpoints: TestPointLibraryPort,
    history: RunHistoryPort | None,
    *,
    project_id: str,
    project_version: str,
    diagnostic: bool,
    resolve: bool,
) -> tuple[
    list[dict[str, Any]],
    dict[str, list[dict[str, Any]]],
    dict[str, DurationStat],
]:
    """preview 与 get_task 共用的条目投影。

    共同部分：seq / testpoint_ref / title。
    ``resolve=True`` 时额外计算 latest_frozen_revision（仅 preview 的诊断使用）；
    get_task 不传 resolve，条目里只有清单冻结的修订。
    ``diagnostic=True`` 时再附加 last_run、flags 与诊断。
    """

    ids = [item.testpoint_id for item in items]
    refs = [item.revision_key for item in items]
    briefs = testpoints.get_testpoint_briefs(ids) if ids else {}
    outcomes = (
        testpoints.resolve_revisions(ids, project_version)
        if resolve and ids
        else {}
    )
    versions = testpoints.get_revisions(refs) if refs else {}

    last_results: dict[str, Any] = {}
    durations: dict[str, DurationStat] = {}
    if diagnostic and history is not None and ids:
        last_results = history.get_last_results(project_id, ids)
        durations = history.get_duration_stats(project_id, ids)

    views: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    for item in items:
        stored = versions.get(item.revision_key)
        outcome = outcomes.get(item.testpoint_id)
        latest_frozen_revision = (
            outcome.revision.revision_ver
            if outcome is not None and outcome.ok
            else None
        )
        brief = briefs.get(item.testpoint_id)

        view: dict[str, Any] = {
            "seq": item.seq,
            "testpoint_ref": item.testpoint_ref.to_dict(),
            "title": brief.title
            if brief is not None
            else (
                stored.title
                if stored is not None
                else item.testpoint_ref.title
            ),
        }
        if resolve:
            view["latest_frozen_revision"] = latest_frozen_revision

        if not diagnostic:
            views.append(view)
            continue

        flags: list[str] = []
        if item.testpoint_ref.pinned:
            flags.append(FLAG_PINNED)

        if stored is None:
            flags.append(FLAG_REVISION_MISSING)
            errors.append(
                {
                    "code": ErrorCode.REVISION_NOT_FOUND.value,
                    "testpoint_id": item.testpoint_id,
                    "message": "清单引用的修订在用例库中不存在",
                }
            )
        else:
            payload = testpoints.get_testpoint_payload(
                item.testpoint_id, item.revision_ver
            )
            current_hash = (
                compute_testpoint_content_hash(payload)
                if payload is not None
                else None
            )
            if current_hash is None:
                flags.append(FLAG_REVISION_MISSING)
                errors.append(
                    {
                        "code": ErrorCode.REVISION_NOT_FOUND.value,
                        "testpoint_id": item.testpoint_id,
                        "message": "无法读取该修订的实现正文",
                    }
                )
            elif current_hash != item.content_hash:
                flags.append(FLAG_CONTENT_CHANGED)
                errors.append(
                    {
                        "code": ErrorCode.TESTPOINT_CONTENT_CHANGED.value,
                        "testpoint_id": item.testpoint_id,
                        "message": "同修订内容指纹已变化，锁定会被拒绝",
                    }
                )

        if outcome is not None and not outcome.ok:
            code = outcome.code or ErrorCode.NO_APPLICABLE_REVISION.value
            flags.append(code)
            errors.append(
                {
                    "code": code,
                    "testpoint_id": item.testpoint_id,
                    "message": REJECT_MESSAGES.get(code, "目标版本下无法解析该测试点"),
                }
            )
        elif (
            latest_frozen_revision is not None
            and latest_frozen_revision != item.revision_ver
        ):
            # 解析结果与清单记录不一致就提示；
            # PINNED 条目同样提示，只是额外带 PINNED 标记供审核区分
            flags.append(FLAG_SUPERSEDED)
            warnings.append(
                {
                    "code": ErrorCode.SUPERSEDED.value,
                    "testpoint_id": item.testpoint_id,
                    "message": f"存在更新的适用修订 r{latest_frozen_revision}",
                }
            )

        last_run = last_results.get(item.testpoint_id)
        if last_run is not None:
            version_mismatch = (
                last_run.project_version is not None
                and last_run.project_version != project_version
            )
            stale = (
                last_run.revision_ver != item.revision_ver
                or (
                    last_run.content_hash is not None
                    and last_run.content_hash != item.content_hash
                )
                or version_mismatch
            )
            if stale:
                flags.append(FLAG_STALE)
                warnings.append(
                    {
                        "code": FLAG_STALE,
                        "testpoint_id": item.testpoint_id,
                        "message": (
                            "上次结果来自不同的修订、内容或项目版本，"
                            "不能作为跳过依据"
                        ),
                    }
                )
            view["last_run"] = {
                "revision_ver": last_run.revision_ver,
                "content_hash": last_run.content_hash,
                "project_version": last_run.project_version,
                "status": last_run.status,
                "run_at": last_run.run_at,
                "stale": stale,
                "version_mismatch": version_mismatch,
            }
        else:
            view["last_run"] = None

        stat = durations.get(item.testpoint_id)
        if stat is None or stat.samples <= 0:
            flags.append(FLAG_DURATION_UNKNOWN)
            view["duration_median_ms"] = None
        else:
            view["duration_median_ms"] = stat.median_ms

        view["flags"] = flags
        views.append(view)

    return views, {"errors": errors, "warnings": warnings}, durations


def summarize(
    items: Sequence[PlanItem], durations: dict[str, DurationStat]
) -> dict[str, Any]:
    """条目数 / 预计总耗时 / 耗时未知条目数；不修改清单。"""

    total_ms = 0.0
    unknown = 0
    for item in items:
        stat = durations.get(item.testpoint_id)
        if stat is None or stat.samples <= 0:
            unknown += 1
        else:
            total_ms += stat.median_ms
    return {
        "item_count": len(items),
        "est_total_sec": round(total_ms / 1000, 2),
        "duration_unknown_count": unknown,
    }
