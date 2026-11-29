"""结果模块应用层：记录 RunRecord、查询与对比。

这里不调用执行器；执行由执行器订阅 ``TaskStarted`` 完成，结果通过
``TaskExecCompleted`` 交回本模块。结果模块只接收已经完成的
``ExecutionOutcome``，或者在执行器整体失败时接收一个中止原因。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from stsd.shared.execution_contract import TestPointOutcome

from ..domain.model import (
    FinalizeResult,
    RunRecord,
    RunStatus,
    TestPointResult,
)
from ..domain.errors import InvalidArgument, InvalidExecution, RunNotFound
from ..ports import TaskPlanSnapshot
from ..command import (
    CompareRuns,
    GetRun,
    ListRuns,
    RecordAbortedExecution,
    RecordExecution,
    RecordRun,
)
from . import views
from .ledger import finalize_with_evidence
from .unit_of_work import AbstractUnitOfWork


# ===========================================================================
# 记录执行结果（不负责执行）
# ===========================================================================
def record_execution(
    uow: AbstractUnitOfWork, command: RecordExecution
) -> views.ExecutionWriteResult:
    """把一次执行结果收尾到已登记的那条 RUNNING 上。

    收尾用守卫 UPDATE（``WHERE status='RUNNING'``）：重复投递的事件影响
    0 行，直接忽略；只有赢得状态转换的那一次才写证据。
    """

    snapshot = command.snapshot

    if command.outcome.status == "aborted":
        return _finish_aborted(uow, command.run_id, "执行器返回 aborted")

    try:
        results = _map_results(snapshot, command.outcome.testpoints)
        summary = RunRecord.summarize(results)
    except (InvalidExecution, ValueError) as exc:
        # 结果条目不匹配或重复时，保留一条可查的 ABORTED 记录，不抛到 API。
        return _finish_aborted(uow, command.run_id, str(exc))

    status = (
        RunStatus.SUCCEEDED
        if summary["failed"] == 0 and summary["error"] == 0
        else RunStatus.FAILED
    )
    changed = finalize_with_evidence(
        uow,
        run_id=command.run_id,
        status=status,
        summary=summary,
        error_message=None,
        results=results,
    )
    if changed is FinalizeResult.NOT_FOUND:
        raise RunNotFound(command.run_id)
    return views.ExecutionWriteResult(
        run_id=command.run_id,
        status=status.value,
        summary=summary,
        ignored=changed is FinalizeResult.ALREADY_FINAL,
    )


def record_aborted_execution(
    uow: AbstractUnitOfWork, command: RecordAbortedExecution
) -> views.ExecutionWriteResult:
    """执行器整体抛错（或快照读取失败）时，把登记的 run 收尾为 ABORTED。

    ``snapshot`` 可能为 None（读快照这一步就失败了）；有快照时保留计划
    条目数，方便界面显示“本应执行多少条”。
    """

    summary = None
    if command.snapshot is not None:
        summary = {
            "total": len(command.snapshot.items),
            "passed": 0,
            "failed": 0,
            "error": 0,
            "skipped_steps": 0,
            "duration_ms": 0.0,
        }
    return _finish_aborted(
        uow, command.run_id, command.error_message, summary=summary
    )


def record_run(
    uow: AbstractUnitOfWork, command: RecordRun
) -> views.ExecutionWriteResult:
    """结果写入接口：外部执行器已完成 RunRecord 时，直接保存。"""
    return _persist(uow, command.run)


# ===========================================================================
# 查询
# ===========================================================================
def get_run(
    uow: AbstractUnitOfWork, command: GetRun
) -> views.RunDetail:
    """读取一次 RunRecord。

    ``include_steps=True`` 聚合，带逐步骤证据与用例快照；
    ``include_steps=False`` 投影查询，**数据库层面就不读** ``steps``
    与 ``testpoint_snapshot``。
    """

    with uow:
        if command.include_steps:
            run = uow.runs.get(command.run_id)
            if run is None:
                raise RunNotFound(command.run_id)
            return views.RunDetail.from_dict(
                views.run_detail(run)
            )

        header = uow.runs.header(command.run_id)
        if header is None:
            raise RunNotFound(command.run_id)
        rows = uow.runs.result_rows([command.run_id])
        return views.RunDetail.from_dict(
            views.run_detail_light(header, rows)
        )


def list_runs(
    uow: AbstractUnitOfWork, command: ListRuns
) -> list[views.RunSummary]:
    """按清单/时间列出 RunRecord；只返回 summary，不加载逐条步骤。"""

    with uow:
        return [
            views.RunSummary.from_dict(views.run_summary(run))
            for run in uow.runs.list_runs(
                task_id=command.task_id, limit=command.limit
            )
        ]


def compare_runs(
    uow: AbstractUnitOfWork, command: CompareRuns
) -> views.RunComparison:
    """比较两次执行：只读 run 头与条目四列，不加载任何证据。

    可比性校验（存在、同任务、均已结束）走轻量查询；差异计算在内存中
    对几十行做，不经过 ``RunRecord`` 聚合。
    """

    with uow:
        headers = uow.runs.headers([command.base_run_id, command.variant_run_id])
        base = headers.get(command.base_run_id)
        variant = headers.get(command.variant_run_id)
        if base is None:
            raise RunNotFound(command.base_run_id)
        if variant is None:
            raise RunNotFound(command.variant_run_id)
        if base["task_id"] != variant["task_id"]:
            raise InvalidArgument("两条执行记录必须来自同一任务")
        for header in (base, variant):
            if header["status"] == RunStatus.RUNNING.value:
                raise InvalidArgument(
                    f"执行 {header['run_id']} 尚未完成，不能比较"
                )
        rows = uow.runs.result_rows(
            [command.base_run_id, command.variant_run_id]
        )
        return views.RunComparison.from_dict(
            views.compare_runs(base, variant, rows)
        )


# ===========================================================================
# 内部
# ===========================================================================
def _finish_aborted(
    uow: AbstractUnitOfWork,
    run_id: str,
    message: str,
    *,
    summary: dict[str, Any] | None = None,
) -> views.ExecutionWriteResult:
    """把登记的 run 收尾为 ABORTED；重复投递时 ignored=True。"""

    changed = finalize_with_evidence(
        uow,
        run_id=run_id,
        status=RunStatus.ABORTED,
        summary=summary,
        error_message=message,
        results=None,
    )
    if changed is FinalizeResult.NOT_FOUND:
        raise RunNotFound(run_id)
    return views.ExecutionWriteResult(
        run_id=run_id,
        status=RunStatus.ABORTED.value,
        summary=summary,
        error_message=message,
        ignored=changed is FinalizeResult.ALREADY_FINAL,
    )


def _map_results(snapshot: TaskPlanSnapshot, outcomes: Sequence[TestPointOutcome]) -> list[TestPointResult]:
    items = {item.seq: item for item in snapshot.items}
    if len(outcomes) != len(snapshot.items):
        raise InvalidExecution("执行器返回的用例数与清单条目数不一致")
    results: list[TestPointResult] = []
    for outcome in outcomes:
        item = items.get(outcome.seq)
        if item is None:
            raise InvalidExecution(f"执行器返回了清单中不存在的 seq={outcome.seq}")
        if item.testpoint_id != outcome.testpoint_id:
            raise InvalidExecution(
                f"seq={outcome.seq} 的用例不一致: {item.testpoint_id} != {outcome.testpoint_id}"
            )
        results.append(TestPointResult.from_outcome(outcome, item.payload))
    results.sort(key=lambda item: item.seq)
    return results


def _persist(uow: AbstractUnitOfWork, run: RunRecord) -> views.ExecutionWriteResult:
    with uow:
        uow.runs.add(run)
        uow.commit()
    return views.ExecutionWriteResult(
        run_id=run.run_id,
        status=str(run.status),
        summary=run.summary,
        error_message=run.error_message,
    )
