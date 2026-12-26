"""一次执行的结果记录。

结果模块只保存执行器通过 ``TaskExecCompleted`` 交回的事实：本次执行是哪
个任务的哪一次（``task_id`` / ``run_id``），以及每条修订的结论、原始输出
和耗时。为便于历史展示，它还保存任务标题、项目版本和修订标题的快照；
这些快照不参与执行判断。它不推断执行环境，也不解析输出格式。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from stsd.shared.execution import (
    OUTCOME_KINDS,
    CheckResult,
    PerformanceMetrics,
    classify_revision_outcome,
    summarize_outcome_reason,
)

from ...common import utc_now
from .errors import InvalidEvent


class ResultStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    NOT_RUN = "not_run"


@dataclass
class RevisionResultRecord:
    """某条修订在一次执行中的结论。"""

    position: int
    testpoint_id: str
    revision_ver: int
    status: ResultStatus
    output: str
    duration_ms: float
    testpoint_name: str = ""
    checks: tuple[CheckResult, ...] = ()
    trace_count: int = 0
    outcome_kind: str = ""
    outcome_reason: str = ""
    perf_metrics: PerformanceMetrics | None = None

    @property
    def key(self) -> tuple[str, int]:
        return (self.testpoint_id, self.revision_ver)

    @classmethod
    def from_values(
        cls,
        position: int,
        testpoint_id: str,
        revision_ver: int,
        status: object,
        output: str,
        duration_ms: float,
        testpoint_name: str = "",
        checks: Sequence[CheckResult] = (),
        trace_count: int = 0,
        outcome_kind: str = "",
        outcome_reason: str = "",
        perf_metrics: PerformanceMetrics | None = None,
    ) -> RevisionResultRecord:
        if not isinstance(position, int) or position < 0:
            raise InvalidEvent("result position must be a non-negative integer")
        if not isinstance(testpoint_id, str) or not testpoint_id:
            raise InvalidEvent("testpoint_id must be a non-empty string")
        if (
            isinstance(revision_ver, bool)
            or not isinstance(revision_ver, int)
            or revision_ver < 1
        ):
            raise InvalidEvent("revision_ver must be a positive integer")
        if not isinstance(output, str):
            raise InvalidEvent("output must be a string")
        if (
            isinstance(duration_ms, bool)
            or not isinstance(duration_ms, (int, float))
            or duration_ms < 0
        ):
            raise InvalidEvent("duration_ms must be a non-negative number")
        if not isinstance(testpoint_name, str):
            raise InvalidEvent("testpoint_name must be a string")
        if isinstance(checks, (str, bytes)) or not isinstance(
            checks, Sequence
        ):
            raise InvalidEvent("checks must be a sequence of CheckResult")
        if not all(isinstance(check, CheckResult) for check in checks):
            raise InvalidEvent("checks must be CheckResult objects")
        if (
            isinstance(trace_count, bool)
            or not isinstance(trace_count, int)
            or trace_count < 0
        ):
            raise InvalidEvent(
                "trace_count must be a non-negative integer"
            )
        try:
            normalized_status = ResultStatus(status)
        except ValueError as exc:
            raise InvalidEvent(
                f"unknown revision status {status!r}"
            ) from exc
        resolved_outcome = (
            outcome_kind
            if isinstance(outcome_kind, str) and outcome_kind in OUTCOME_KINDS
            else classify_revision_outcome(
                normalized_status.value,
                output=output,
                checks=tuple(checks),
            )
        )
        resolved_reason = (
            outcome_reason.strip()
            if isinstance(outcome_reason, str) and outcome_reason.strip()
            else summarize_outcome_reason(
                resolved_outcome,
                status=normalized_status.value,
                output=output,
                checks=tuple(checks),
            )
        )
        if perf_metrics is not None and not isinstance(
            perf_metrics, PerformanceMetrics
        ):
            raise InvalidEvent(
                "perf_metrics must be a PerformanceMetrics object or None"
            )
        return cls(
            position=position,
            testpoint_id=testpoint_id,
            revision_ver=revision_ver,
            status=normalized_status,
            output=output,
            duration_ms=float(duration_ms),
            testpoint_name=testpoint_name,
            checks=tuple(checks),
            trace_count=trace_count,
            outcome_kind=resolved_outcome,
            outcome_reason=resolved_reason,
            perf_metrics=perf_metrics,
        )


@dataclass
class RunRecord:
    """一次执行的全部修订结论；``run_id`` 就是执行器给的 ``task_run_id``。"""

    run_id: str
    task_id: str
    task_name: str
    project_version: str
    received_at: datetime
    target_base_url: str = ""
    env_name: str = ""
    target_version: str = ""
    results: list[RevisionResultRecord] = field(default_factory=list)

    @classmethod
    def create(
        cls,
        run_id: str,
        task_id: str,
        results: Sequence[RevisionResultRecord],
        *,
        task_name: str = "",
        project_version: str = "",
        target_base_url: str = "",
        env_name: str = "",
        target_version: str = "",
        received_at: datetime | None = None,
    ) -> RunRecord:
        if not isinstance(run_id, str) or not run_id:
            raise InvalidEvent("run_id must be a non-empty string")
        if not isinstance(task_id, str) or not task_id:
            raise InvalidEvent("task_id must be a non-empty string")
        if not isinstance(task_name, str):
            raise InvalidEvent("task_name must be a string")
        if not isinstance(project_version, str):
            raise InvalidEvent("project_version must be a string")
        if not isinstance(target_base_url, str):
            raise InvalidEvent("target_base_url must be a string")
        if not isinstance(env_name, str):
            raise InvalidEvent("env_name must be a string")
        if not isinstance(target_version, str):
            raise InvalidEvent("target_version must be a string")
        if not all(isinstance(item, RevisionResultRecord) for item in results):
            raise InvalidEvent("results must be RevisionResultRecord objects")

        records = list(results)
        keys = [record.key for record in records]
        if len(keys) != len(set(keys)):
            raise InvalidEvent("duplicate revision in one execution result")

        return cls(
            run_id=run_id,
            task_id=task_id,
            task_name=task_name,
            project_version=project_version,
            received_at=received_at or utc_now(),
            target_base_url=target_base_url,
            env_name=env_name,
            target_version=target_version,
            results=records,
        )

    def counts(self) -> dict[str, int]:
        """按状态计数；只统计事件里实际出现的条目。"""

        counts = {
            "total": len(self.results),
            "passed": 0,
            "failed": 0,
            "error": 0,
            "not_run": 0,
        }
        for result in self.results:
            counts[result.status.value] += 1
        return counts

    def outcome_counts(self) -> dict[str, int]:
        """按结构化交互结果分类计数。"""

        counts = {
            "business_success": 0,
            "business_rejected": 0,
            "timeout": 0,
            "connection_error": 0,
            "assertion_failed": 0,
            "execution_error": 0,
            "not_run": 0,
        }
        for result in self.results:
            kind = (
                result.outcome_kind
                if result.outcome_kind in OUTCOME_KINDS
                else classify_revision_outcome(
                    result.status.value,
                    output=result.output,
                    checks=result.checks,
                )
            )
            counts[kind] = counts.get(kind, 0) + 1
        return counts
