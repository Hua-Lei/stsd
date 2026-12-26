"""结果子模块的应用层：保存事件交回的结果，并提供只读查询。

这里唯一的写操作是 ``record_task_results``。它不推断执行状态、不生成
计划快照、不把保存失败改写成另一种业务结论；事件是什么就保存什么。
"""

from __future__ import annotations

from stsd.shared.execution import (
    HttpTrace,
    classify_revision_outcome,
    summarize_outcome_reason,
)

from collections.abc import Sequence

from ..command import (
    CompareRuns,
    GetRevisionTraces,
    GetRun,
    ListRuns,
    RecordTaskResults,
)
from ..domain.errors import InvalidArgument, RunNotFound
from ..domain.model import RevisionResultRecord, RunRecord
from . import views
from .unit_of_work import AbstractUnitOfWork


def record_task_results(
    uow: AbstractUnitOfWork, command: RecordTaskResults
) -> views.RunView:
    """把一次执行结果原样保存；同一 ``run_id`` 重复投递时返回已保存的记录。"""

    with uow:
        existing = uow.runs.get(command.run_id)
        if existing is not None:
            return views.detail(existing)

        records = []
        evidence = []
        for position, result in enumerate(command.results):
            traces = tuple(result.http_traces)
            outcome_kind = (
                result.outcome_kind
                or classify_revision_outcome(
                    result.status,
                    output=result.output,
                    checks=tuple(result.checks),
                    http_traces=traces,
                )
            )
            outcome_reason = (
                result.outcome_reason
                or summarize_outcome_reason(
                    outcome_kind,
                    status=result.status,
                    output=result.output,
                    checks=tuple(result.checks),
                    http_traces=traces,
                )
            )
            records.append(
                RevisionResultRecord.from_values(
                    position,
                    result.testpoint_id,
                    result.revision_ver,
                    result.status,
                    result.output,
                    result.duration_ms,
                    command.testpoint_names.get(
                        (result.testpoint_id, result.revision_ver), ""
                    ),
                    checks=tuple(result.checks),
                    trace_count=len(traces),
                    outcome_kind=outcome_kind,
                    outcome_reason=outcome_reason,
                    perf_metrics=result.perf_metrics,
                )
            )
            if traces:
                evidence.append(
                    (
                        result.testpoint_id,
                        result.revision_ver,
                        traces,
                    )
                )
        run = RunRecord.create(
            run_id=command.run_id,
            task_id=command.task_id,
            task_name=command.task_name or command.task_id,
            project_version=command.project_version,
            target_base_url=command.target_base_url,
            env_name=command.env_name,
            target_version=command.target_version,
            results=records,
        )
        uow.runs.add(run)
        for testpoint_id, revision_ver, traces in evidence:
            uow.runs.add_traces(
                command.run_id, testpoint_id, revision_ver, traces
            )
        uow.commit()
        return views.detail(run)


def get_run(
    uow: AbstractUnitOfWork, command: GetRun
) -> views.RunView:
    with uow:
        run = uow.runs.get(command.run_id)
        if run is None:
            raise RunNotFound(command.run_id)
        return views.detail(run)


def list_runs(
    uow: AbstractUnitOfWork, command: ListRuns
) -> list[views.RunSummary]:
    limit = _normalize_limit(command.limit)
    task_id = _normalize_task_id(command.task_id)
    task_ids = (
        tuple(tid.strip() for tid in command.task_ids if tid and tid.strip())
        if command.task_ids is not None
        else None
    )
    if task_id is None and task_ids is not None and not task_ids:
        return []
    with uow:
        if hasattr(uow.runs, "list_run_summaries"):
            return uow.runs.list_run_summaries(
                task_id, limit, task_ids=task_ids
            )
        if task_ids is not None:
            return [
                views.summary(run)
                for run in uow.runs.list_runs(
                    task_id, limit, task_ids=task_ids
                )
            ]
        return [
            views.summary(run)
            for run in uow.runs.list_runs(task_id, limit)
        ]


def get_revision_traces(
    uow: AbstractUnitOfWork, command: GetRevisionTraces
) -> list[HttpTrace]:
    """按需读取一条修订的 HTTP 现场证据，没有证据时返回空列表。"""

    with uow:
        if uow.runs.get(command.run_id) is None:
            raise RunNotFound(command.run_id)
        return list(
            uow.runs.get_traces(
                command.run_id, command.testpoint_id, command.revision_ver
            )
        )


def compare_runs(
    uow: AbstractUnitOfWork, command: CompareRuns
) -> views.RunComparisonView:
    """按 testpoint_id 对齐两次 Run，返回状态变化、修订变化与检查项差异。"""

    base_id = _require_text(command.base_run_id, "base_run_id")
    target_id = _require_text(command.target_run_id, "target_run_id")
    if base_id == target_id:
        raise InvalidArgument("base_run_id and target_run_id must differ")
    with uow:
        base = uow.runs.get(base_id)
        if base is None:
            raise RunNotFound(base_id)
        target = uow.runs.get(target_id)
        if target is None:
            raise RunNotFound(target_id)
        base_results = {item.testpoint_id: item for item in base.results}
        target_results = {item.testpoint_id: item for item in target.results}
        order = [item.testpoint_id for item in base.results]
        order.extend(
            item.testpoint_id
            for item in target.results
            if item.testpoint_id not in base_results
        )
        items: list[views.RunComparisonItemView] = []
        counts = {
            "fixed": 0,
            "regressed": 0,
            "still_failing": 0,
            "still_passing": 0,
            "only_in_base": 0,
            "only_in_target": 0,
            "other": 0,
            "revision_changed": 0,
        }
        for testpoint_id in order:
            base_item = base_results.get(testpoint_id)
            target_item = target_results.get(testpoint_id)
            change = _classify_change(base_item, target_item)
            counts[change] = counts.get(change, 0) + 1
            revision_changed = (
                base_item is not None
                and target_item is not None
                and base_item.revision_ver != target_item.revision_ver
            )
            if revision_changed:
                counts["revision_changed"] += 1
            name = (
                (target_item.testpoint_name if target_item else "")
                or (base_item.testpoint_name if base_item else "")
                or testpoint_id
            )
            items.append(
                views.RunComparisonItemView(
                    testpoint_id=testpoint_id,
                    testpoint_name=name,
                    change=change,
                    revision_changed=revision_changed,
                    base=(
                        views.revision_view(base_item)
                        if base_item is not None
                        else None
                    ),
                    target=(
                        views.revision_view(target_item)
                        if target_item is not None
                        else None
                    ),
                    check_diffs=_check_diffs(
                        base_item.checks if base_item else (),
                        target_item.checks if target_item else (),
                    ),
                    perf_diff=_perf_diff(
                        base_item.perf_metrics if base_item else None,
                        target_item.perf_metrics if target_item else None,
                    ),
                )
            )
        return views.RunComparisonView(
            base=views.summary(base),
            target=views.summary(target),
            summary=views.RunComparisonSummary(
                total=len(items), **counts
            ),
            items=tuple(items),
        )


def _classify_change(base, target) -> str:
    if base is None:
        return "only_in_target"
    if target is None:
        return "only_in_base"
    base_status = base.status.value
    target_status = target.status.value

    def failing(status: str) -> bool:
        return status in ("failed", "error")

    if base_status == "passed" and target_status == "passed":
        return "still_passing"
    if failing(base_status) and target_status == "passed":
        return "fixed"
    if base_status == "passed" and failing(target_status):
        return "regressed"
    if failing(base_status) and failing(target_status):
        return "still_failing"
    return "other"


def _check_diffs(base_checks: Sequence, target_checks: Sequence):
    base_by_name = {check.name: check for check in base_checks}
    target_by_name = {check.name: check for check in target_checks}
    ordered = [check.name for check in base_checks]
    ordered.extend(
        check.name for check in target_checks if check.name not in base_by_name
    )
    diffs: list[views.CheckDiffView] = []
    for name in ordered:
        base = base_by_name.get(name)
        target = target_by_name.get(name)
        base_status = base.status if base is not None else None
        target_status = target.status if target is not None else None
        base_message = base.message if base is not None else ""
        target_message = target.message if target is not None else ""
        diffs.append(
            views.CheckDiffView(
                name=name,
                base_status=base_status,
                target_status=target_status,
                base_message=base_message,
                target_message=target_message,
                changed=(
                    base_status != target_status
                    or base_message != target_message
                ),
            )
        )
    return tuple(diffs)


def _pct_delta(base_value: float, target_value: float) -> float | None:
    if base_value <= 0:
        return None
    return round((target_value - base_value) / base_value * 100.0, 2)


def _perf_diff(base_perf, target_perf) -> views.PerfDiffView | None:
    if base_perf is None or target_perf is None:
        return None
    return views.PerfDiffView(
        base_rps=base_perf.rps,
        target_rps=target_perf.rps,
        rps_delta_pct=_pct_delta(base_perf.rps, target_perf.rps),
        base_avg_ms=base_perf.avg_ms,
        target_avg_ms=target_perf.avg_ms,
        avg_ms_delta_pct=_pct_delta(base_perf.avg_ms, target_perf.avg_ms),
        base_p95_ms=base_perf.p95_ms,
        target_p95_ms=target_perf.p95_ms,
        p95_ms_delta_pct=_pct_delta(base_perf.p95_ms, target_perf.p95_ms),
        base_p99_ms=base_perf.p99_ms,
        target_p99_ms=target_perf.p99_ms,
        p99_ms_delta_pct=_pct_delta(base_perf.p99_ms, target_perf.p99_ms),
        base_error_rate=base_perf.error_rate,
        target_error_rate=target_perf.error_rate,
        error_rate_delta=round(
            target_perf.error_rate - base_perf.error_rate, 6
        ),
    )


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f"{field_name} must be a non-empty string")
    return value.strip()


def _normalize_limit(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
        or value > 1000
    ):
        raise InvalidArgument("limit 必须是 1 到 1000 之间的整数")
    return value


def _normalize_task_id(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument("task_id 必须是非空字符串")
    return value
