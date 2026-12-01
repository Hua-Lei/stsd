"""结果子模块的读模型。"""

from __future__ import annotations

from dataclasses import dataclass

from ...common import to_iso
from ..domain.model import RunRecord


@dataclass(frozen=True)
class RevisionResultView:
    position: int
    testpoint_id: str
    revision_ver: int
    status: str
    output: str
    duration_ms: float


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    task_id: str
    received_at: str | None
    counts: dict[str, int]


@dataclass(frozen=True)
class RunView(RunSummary):
    results: tuple[RevisionResultView, ...] = ()


def summary(run: RunRecord) -> RunSummary:
    return RunSummary(
        run_id=run.run_id,
        task_id=run.task_id,
        received_at=to_iso(run.received_at),
        counts=run.counts(),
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
                status=result.status.value,
                output=result.output,
                duration_ms=result.duration_ms,
            )
            for result in run.results
        ),
    )
