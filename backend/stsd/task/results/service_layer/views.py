"""结果子模块的读模型。"""

from __future__ import annotations

from dataclasses import dataclass, field

from stsd.shared.execution import (
    OUTCOME_KINDS,
    CheckResult,
    PerformanceMetrics,
    classify_revision_outcome,
    summarize_outcome_reason,
)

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
    outcome_kind: str = ""
    outcome_reason: str = ""
    perf_metrics: PerformanceMetrics | None = None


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
    outcome_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class RunView(RunSummary):
    results: tuple[RevisionResultView, ...] = ()


@dataclass(frozen=True)
class CheckDiffView:
    name: str
    base_status: str | None = None
    target_status: str | None = None
    base_message: str = ""
    target_message: str = ""
    changed: bool = False


@dataclass(frozen=True)
class PerfDiffView:
    base_rps: float
    target_rps: float
    rps_delta_pct: float | None = None
    base_avg_ms: float = 0.0
    target_avg_ms: float = 0.0
    avg_ms_delta_pct: float | None = None
    base_p95_ms: float = 0.0
    target_p95_ms: float = 0.0
    p95_ms_delta_pct: float | None = None
    base_p99_ms: float = 0.0
    target_p99_ms: float = 0.0
    p99_ms_delta_pct: float | None = None
    base_error_rate: float = 0.0
    target_error_rate: float = 0.0
    error_rate_delta: float = 0.0


@dataclass(frozen=True)
class RunComparisonItemView:
    testpoint_id: str
    testpoint_name: str
    change: str
    revision_changed: bool
    base: RevisionResultView | None = None
    target: RevisionResultView | None = None
    check_diffs: tuple[CheckDiffView, ...] = ()
    perf_diff: PerfDiffView | None = None


@dataclass(frozen=True)
class RunComparisonSummary:
    total: int
    fixed: int
    regressed: int
    still_failing: int
    still_passing: int
    only_in_base: int
    only_in_target: int
    revision_changed: int
    other: int = 0


@dataclass(frozen=True)
class RunComparisonView:
    base: RunSummary
    target: RunSummary
    summary: RunComparisonSummary
    items: tuple[RunComparisonItemView, ...]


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
        outcome_counts=run.outcome_counts(),
    )


def revision_view(result) -> RevisionResultView:
    status = (
        result.status.value
        if hasattr(result.status, "value")
        else str(result.status)
    )
    raw_kind = getattr(result, "outcome_kind", "")
    outcome_kind = (
        raw_kind
        if isinstance(raw_kind, str) and raw_kind in OUTCOME_KINDS
        else classify_revision_outcome(
            status, output=result.output, checks=result.checks
        )
    )
    raw_reason = getattr(result, "outcome_reason", "")
    outcome_reason = (
        raw_reason
        if isinstance(raw_reason, str) and raw_reason.strip()
        else summarize_outcome_reason(
            outcome_kind,
            status=status,
            output=result.output,
            checks=result.checks,
        )
    )
    return RevisionResultView(
        position=result.position,
        testpoint_id=result.testpoint_id,
        revision_ver=result.revision_ver,
        testpoint_name=result.testpoint_name,
        status=status,
        output=result.output,
        duration_ms=result.duration_ms,
        checks=result.checks,
        trace_count=result.trace_count,
        outcome_kind=outcome_kind,
        outcome_reason=outcome_reason,
        perf_metrics=getattr(result, "perf_metrics", None),
    )


def detail(run: RunRecord) -> RunView:
    head = summary(run)
    return RunView(
        **{
            field: getattr(head, field)
            for field in RunSummary.__dataclass_fields__
        },
        results=tuple(revision_view(result) for result in run.results),
    )
