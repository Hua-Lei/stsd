"""结果子模块的读模型。"""

from __future__ import annotations

from dataclasses import dataclass

from stsd.shared.execution import CheckResult

from ...common import to_iso
from ..domain.model import RunRecord


@dataclass(frozen=True)
class RevisionResultView:
    position: int
    testpoint_id: str
    revision_ver: int
    testpoint_name: str
    status: str
    output: str
    duration_ms: float
    checks: tuple[CheckResult, ...] = ()
    trace_count: int = 0


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    task_id: str
    task_name: str
    project_version: str
    received_at: str | None
    counts: dict[str, int]
    target_base_url: str = ""
    env_name: str = ""
    target_version: str = ""


@dataclass(frozen=True)
class RunView(RunSummary):
    results: tuple[RevisionResultView, ...] = ()


def summary(run: RunRecord) -> RunSummary:
    return RunSummary(
        run_id=run.run_id,
        task_id=run.task_id,
        task_name=run.task_name,
        project_version=run.project_version,
        received_at=to_iso(run.received_at),
        counts=run.counts(),
        target_base_url=run.target_base_url,
        env_name=run.env_name,
        target_version=run.target_version,
    )


def detail(run: RunRecord) -> RunView:
    head = summary(run)
    return RunView(
        **{
            field: getattr(head, field)
            for field in RunSummary.__dataclass_fields__
        },
        results=tuple(
            RevisionResultView(
                position=result.position,
                testpoint_id=result.testpoint_id,
                revision_ver=result.revision_ver,
                testpoint_name=result.testpoint_name,
                status=result.status.value,
                output=result.output,
                duration_ms=result.duration_ms,
                checks=result.checks,
                trace_count=result.trace_count,
            )
            for result in run.results
        ),
    )
