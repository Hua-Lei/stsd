"""读模型：RunRecord 汇总、用例列表、证据详情、RunRecord 对比。

读接口返回本模块的 frozen dataclass；``service.py`` 负责把仓储投影组装成
这些对象，入口层不再做 dict 到对象的转换。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..domain.model import TestPointResult, RunRecord, StepResult


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    proj_id: str
    task_id: str
    plan_rev: int
    plan_content_hash: str | None
    project_version: str
    kind: str
    status: str
    environment_name: str
    base_url: str
    timeout_seconds: float
    executor_version: str
    source_run_id: str | None
    started_at: str | None
    finished_at: str | None
    dispatched_at: str | None
    executor_started_at: str | None
    cancel_requested_at: str | None
    owner_id: str | None
    summary: dict[str, Any]
    error_message: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunSummary":
        return cls(**{field: data.get(field) for field in cls.__dataclass_fields__})


@dataclass(frozen=True)
class RunTestPointView:
    seq: int
    testpoint_id: str
    revision_ver: int
    content_hash: str
    title: str
    status: str
    error_type: str | None
    message: str
    duration_ms: float
    failed_step: StepResult | None = None
    steps: tuple[StepResult, ...] = ()
    testpoint_snapshot: Any = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunTestPointView":
        failed = data.get("failed_step")
        return cls(
            seq=int(data["seq"]),
            testpoint_id=str(data["testpoint_id"]),
            revision_ver=int(data["revision_ver"]),
            content_hash=str(data["content_hash"]),
            title=str(data.get("title") or ""),
            status=str(data["status"]),
            error_type=data.get("error_type"),
            message=str(data.get("message") or ""),
            duration_ms=float(data.get("duration_ms") or 0.0),
            failed_step=StepResult.from_dict(failed) if failed else None,
            steps=tuple(
                StepResult.from_dict(step)
                for step in data.get("steps", ())
            ),
            testpoint_snapshot=data.get("testpoint_snapshot"),
        )


@dataclass(frozen=True)
class RunDetail(RunSummary):
    testpoints: tuple[RunTestPointView, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunDetail":
        summary = RunSummary.from_dict(data)
        return cls(
            **{
                field: getattr(summary, field)
                for field in RunSummary.__dataclass_fields__
            },
            testpoints=tuple(
                RunTestPointView.from_dict(item)
                for item in data.get("testpoints", ())
            ),
        )


@dataclass(frozen=True)
class CompareRow:
    testpoint_id: str
    base_status: str | None
    variant_status: str | None
    base_version: int | None
    variant_version: int | None
    changed: bool
    base_error_type: str | None
    variant_error_type: str | None


@dataclass(frozen=True)
class RunComparison:
    base_run_id: str
    variant_run_id: str
    base_summary: dict[str, Any]
    variant_summary: dict[str, Any]
    testpoints: tuple[CompareRow, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunComparison":
        return cls(
            base_run_id=str(data["base_run_id"]),
            variant_run_id=str(data["variant_run_id"]),
            base_summary=dict(data.get("base_summary", {})),
            variant_summary=dict(data.get("variant_summary", {})),
            testpoints=tuple(
                CompareRow(**row) for row in data.get("testpoints", ())
            ),
        )


@dataclass(frozen=True)
class ExecutionWriteResult:
    """收尾一次执行的回执：终态、汇总与幂等标记。"""

    run_id: str
    status: str
    summary: dict[str, Any] | None
    ignored: bool = False
    error_message: str | None = None


def run_summary(run: RunRecord) -> dict[str, Any]:
    """RunRecord 元数据 + 汇总，不含逐条结果。"""

    return run.to_dict()


def case_summary(case: TestPointResult) -> dict[str, Any]:
    """用例列表行：状态、首个失败步骤、耗时。"""

    first_bad = _first_bad_step(case)
    return {
        "seq": case.seq,
        "testpoint_id": case.testpoint_id,
        "revision_ver": case.revision_ver,
        "content_hash": case.content_hash,
        "title": case.title,
        "status": case.status.value,
        "error_type": case.error_type,
        "message": case.message,
        "duration_ms": case.duration_ms,
        "failed_step": _step_brief(first_bad) if first_bad else None,
    }


def run_detail(run: RunRecord) -> dict[str, Any]:
    """人类结果页：带逐步骤证据和测试点快照。"""

    testpoints = [
        {
            **case_summary(case),
            "steps": [step.to_dict() for step in case.steps],
            "testpoint_snapshot": case.testpoint_snapshot,
        }
        for case in run.results
    ]
    return {**run_summary(run), "testpoints": testpoints}


def run_detail_light(
    header: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    """轻量结果页：run 头 + 条目摘要，不含 steps / 用例快照。

    条目行来自 ``result_rows`` 的投影查询，数据库没有读取证据列。
    """

    return {
        **header,
        "testpoints": [
            {
                "seq": row["seq"],
                "testpoint_id": row["testpoint_id"],
                "revision_ver": row["revision_ver"],
                "content_hash": row["content_hash"],
                "title": row["title"],
                "status": row["status"],
                "error_type": row["error_type"],
                "message": row["message"],
                "duration_ms": row["duration_ms"],
            }
            for row in rows
        ],
    }


def compare_runs(
    base: dict[str, Any],
    variant: dict[str, Any],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """按 testpoint_id 对齐两次执行，比较状态和修订版本。

    入参是 run 头（dict）与条目四列的投影行，不是两个完整聚合。
    """

    base_map = {
        row["testpoint_id"]: row for row in rows if row["run_id"] == base["run_id"]
    }
    variant_map = {
        row["testpoint_id"]: row
        for row in rows
        if row["run_id"] == variant["run_id"]
    }
    ids = list(dict.fromkeys([*base_map, *variant_map]))
    table = []
    for testpoint_id in ids:
        left = base_map.get(testpoint_id)
        right = variant_map.get(testpoint_id)
        table.append({
            "testpoint_id": testpoint_id,
            "base_status": left["status"] if left else None,
            "variant_status": right["status"] if right else None,
            "base_version": left["revision_ver"] if left else None,
            "variant_version": right["revision_ver"] if right else None,
            "changed": (
                (left["status"] if left else None)
                != (right["status"] if right else None)
                or (left["revision_ver"] if left else None)
                != (right["revision_ver"] if right else None)
            ),
            "base_error_type": left["error_type"] if left else None,
            "variant_error_type": right["error_type"] if right else None,
        })
    return {
        "base_run_id": base["run_id"],
        "variant_run_id": variant["run_id"],
        "base_summary": dict(base["summary"]),
        "variant_summary": dict(variant["summary"]),
        "testpoints": table,
    }


def _first_bad_step(case: TestPointResult) -> StepResult | None:
    return next(
        (step for step in case.steps if step.status.value in ("failed", "error")),
        None,
    )


def _step_brief(step: StepResult) -> dict[str, Any]:
    return {
        "index": step.index,
        "name": step.name,
        "status": step.status.value,
        "error_type": step.error_type,
        "message": step.message,
    }
