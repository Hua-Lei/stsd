"""把结果系统的两段式执行记录适配成任务清单的执行登记端口。"""

from __future__ import annotations

from typing import Any

from ..command import (
    CloseRun,
    DescribeActiveExecution,
    MarkDispatched,
    ReserveExecution,
)
from ..app import ResultsApp


class ResultsExecutionLedger:
    """``ExecutionLedgerPort`` 的结果系统实现。

    TaskList 只调用 ``reserve``；``close`` 由清理/运维路径使用，与结果系统
    内部的收尾共用同一条守卫 UPDATE。
    """

    def __init__(self, results: ResultsApp) -> None:
        self._results = results

    def reserve(
        self,
        *,
        execution_id: str,
        project_id: str,
        task_id: str,
        plan_rev: int,
        content_hash: str | None,
        project_version: str,
        kind: str,
        environment_name: str,
        base_url: str,
        timeout_seconds: float,
        source_run_id: str | None,
        total_items: int,
    ) -> bool:
        return self._results.reserve_execution(
            ReserveExecution(
                project_id=project_id,
                run_id=execution_id,
                task_id=task_id,
                plan_rev=plan_rev,
                plan_content_hash=content_hash,
                project_version=project_version,
                kind=kind,
                environment_name=environment_name,
                base_url=base_url,
                timeout_seconds=timeout_seconds,
                source_run_id=source_run_id,
                total_items=total_items,
            )
        )

    def close(
        self,
        *,
        project_id: str,
        run_id: str,
        status: str,
        summary: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> bool:
        return self._results.close_run(
            CloseRun(
                project_id=project_id,
                run_id=run_id,
                status=status,
                summary=summary,
                error_message=error_message,
            )
        )

    def mark_dispatched(self, project_id: str, run_id: str) -> bool:
        return self._results.mark_dispatched(
            MarkDispatched(project_id=project_id, run_id=run_id)
        )

    def active_execution(
        self, project_id: str, task_id: str
    ) -> dict[str, Any] | None:
        return self._results.describe_active_execution(
            DescribeActiveExecution(project_id=project_id, task_id=task_id)
        )
