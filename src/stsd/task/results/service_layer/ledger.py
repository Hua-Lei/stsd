"""执行的两段式：登记（reserve）与收尾（close）。

- ``reserve_execution``：在发起执行时插入一条 ``RUNNING``。部分唯一索引保证
  同一任务最多一条 RUNNING，冲突时返回 ``False`` 而不是抛异常。
- ``close_run``：守卫式 UPDATE，把 RUNNING 转成终态；只成功一次。
- ``close_stale_runs``：启动清理，把进程崩溃后残留的 RUNNING 追认为 ABORTED。

这三件事都不包含业务判断，只负责状态转换本身；证据写入在 ``service`` 里。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.exc import IntegrityError

from stsd.shared.instance import INSTANCE_ID

from ..command import (
    CancelRun,
    CloseRun,
    CloseStaleRuns,
    DescribeActiveExecution,
    HeartbeatRuns,
    MarkDispatched,
    ReserveExecution,
    SweepTimedOutRuns,
)
from ..domain.errors import InvalidArgument
from ..domain.model import (
    EXECUTOR_VERSION,
    FinalizeResult,
    RunKind,
    RunRecord,
    RunStatus,
)
from .unit_of_work import AbstractUnitOfWork

logger = logging.getLogger(__name__)


def reserve_execution(
    uow: AbstractUnitOfWork, command: ReserveExecution
) -> bool:
    """登记一次执行；该任务已有 RUNNING 时返回 False。"""

    run = RunRecord.create(
        run_id=command.run_id,
        proj_id=command.project_id,
        task_id=command.task_id,
        plan_rev=command.plan_rev,
        plan_content_hash=command.plan_content_hash,
        project_version=command.project_version,
        kind=_normalize_kind(command.kind),
        environment_name=command.environment_name,
        base_url=command.base_url,
        timeout_seconds=command.timeout_seconds,
        executor_version=EXECUTOR_VERSION,
        source_run_id=command.source_run_id,
        total_items=command.total_items,
        owner_id=INSTANCE_ID,
    )

    try:
        with uow:
            if (
                uow.runs.proj_id is not None
                and command.project_id != uow.runs.proj_id
            ):
                raise InvalidArgument(
                    f"项目不一致：{command.project_id} != {uow.runs.proj_id}"
                )
            uow.runs.add(run)
            uow.commit()
    except IntegrityError:
        # 主键冲突（同 id 重复登记）或部分唯一索引冲突（已有 RUNNING）。
        # 两者都是预期内的并发结果，不是异常情况。
        logger.info(
            "reserve rejected: tasklist=%s run=%s",
            command.task_id,
            command.run_id,
        )
        return False
    return True


def close_run(uow: AbstractUnitOfWork, command: CloseRun) -> bool:
    """把一条 RUNNING 收尾为终态；已经收过尾时返回 False。"""

    status = _normalize_status(command.status)
    if status is RunStatus.RUNNING:
        raise InvalidArgument("收尾状态不能是 RUNNING")

    with uow:
        outcome = uow.runs.finalize(
            command.run_id,
            status=status,
            summary=command.summary,
            error_message=command.error_message,
        )
        if outcome is FinalizeResult.UPDATED:
            uow.commit()
            return True
    if outcome is FinalizeResult.NOT_FOUND:
        logger.error("close_run: run 不存在，可能漏了 reserve: %s", command.run_id)
    return False


def mark_dispatched(uow: AbstractUnitOfWork, command: MarkDispatched) -> bool:
    """记录事件已成功入队；失败只影响清理判定，不影响执行。"""

    with uow:
        changed = uow.runs.mark_dispatched(command.run_id)
        if changed:
            uow.commit()
    if not changed:
        logger.warning(
            "mark_dispatched: 未更新（run 不存在或已标记）: %s", command.run_id
        )
    return changed


def heartbeat_runs(
    uow: AbstractUnitOfWork, command: HeartbeatRuns
) -> int:
    """刷新本进程名下所有 RUNNING 的心跳；返回刷新条数。"""

    with uow:
        count = uow.runs.heartbeat(command.owner_id)
        if count:
            uow.commit()
    return count


def cancel_run(uow: AbstractUnitOfWork, command: CancelRun) -> bool:
    """请求取消；执行器会在下一个测试点之前停下。"""

    with uow:
        changed = uow.runs.request_cancel(command.run_id)
        if changed:
            uow.commit()
    if not changed:
        logger.info("cancel_run: run 不存在或已结束: %s", command.run_id)
    return changed


def describe_active_execution(
    uow: AbstractUnitOfWork, command: DescribeActiveExecution
) -> dict[str, Any] | None:
    """只读：当前任务上的活动执行；没有则返回 None。"""

    with uow:
        return uow.runs.active_execution(command.task_id)


def sweep_timed_out_runs(
    uow: AbstractUnitOfWork, command: SweepTimedOutRuns | None = None
) -> int:
    """回收卡住的执行；返回被追认的条数。"""

    command = command or SweepTimedOutRuns()
    with uow:
        count = uow.runs.close_timed_out(
            heartbeat_ttl_seconds=command.heartbeat_ttl_seconds,
            stale_seconds=command.stale_seconds,
            task_id=command.task_id,
        )
        if count:
            uow.commit()
    if count:
        logger.warning("swept %d stuck execution(s)", count)
    return count


def close_stale_runs(
    uow: AbstractUnitOfWork, command: CloseStaleRuns | None = None
) -> int:
    """启动清理；只回收心跳已过期的执行。"""

    command = command or CloseStaleRuns()
    with uow:
        count = uow.runs.close_stale_runs(
            command.reason, command.heartbeat_ttl_seconds
        )
        if count:
            uow.commit()
    if count:
        logger.warning("closed %d stale RUNNING execution(s)", count)
    return count


def finalize_with_evidence(
    uow: AbstractUnitOfWork,
    *,
    run_id: str,
    status: RunStatus,
    summary: dict[str, Any] | None,
    error_message: str | None,
    results: list[Any] | None = None,
) -> FinalizeResult:
    """收尾并（可选）写入证据，二者在同一事务里完成。

    返回 ``FinalizeResult``：``ALREADY_FINAL`` 是重复投递（忽略），
    ``NOT_FOUND`` 说明调用方漏了 ``reserve``，调用方必须告警而不是静默丢弃。
    """

    with uow:
        outcome = uow.runs.finalize(
            run_id,
            status=status,
            summary=summary,
            error_message=error_message,
        )
        if outcome is FinalizeResult.ALREADY_FINAL:
            logger.info("ignore duplicate close: %s", run_id)
            return outcome
        if outcome is FinalizeResult.NOT_FOUND:
            logger.error(
                "finalize: run 不存在，可能漏了 reserve: %s", run_id
            )
            return outcome
        if results:
            uow.runs.add_results(run_id, results)
        uow.commit()
    return outcome


def _normalize_kind(kind: RunKind | str) -> RunKind:
    if isinstance(kind, RunKind):
        return kind
    try:
        return RunKind(str(kind).upper())
    except ValueError as exc:
        raise InvalidArgument(f"未知 RunKind: {kind!r}") from exc


def _normalize_status(value: str) -> RunStatus:
    try:
        return RunStatus(str(value).upper())
    except ValueError as exc:
        raise InvalidArgument(f"未知 RunStatus: {value!r}") from exc
