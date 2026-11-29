"""把结果库适配成任务清单的 RunHistoryPort。

两个查询都是**全项目范围**：同一个测试点可能在别的任务里跑过，preview 需要
知道它最近在整个项目里的证据状态，而不是只看当前任务。任务内的“跑过没有”
由 ``TaskExecutionStatusPort`` 负责，两者不要混用。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import timedelta
from statistics import median

from stsd.shared.task_contract import DurationStat, LastRun

from ..domain.model import utc_now
from ..service_layer.unit_of_work import AbstractUnitOfWork as ResultUoW


class PlanHistoryAdapter:
    """把 Results 的最近结果与耗时样本适配成 TaskList 的只读端口。

    只读：tasklist preview 调用时不能写结果库。
    """

    def __init__(self, uow_factory: Callable[[str], ResultUoW]) -> None:
        self._uow_factory = uow_factory

    def get_last_results(
        self, project_id: str, testpoint_ids: Sequence[str]
    ) -> dict[str, LastRun | None]:
        """每个测试点在全项目范围内最近一次结果；没有执行记录返回 None。"""

        with self._uow_factory(project_id) as uow:
            details = uow.runs.latest_result_details(testpoint_ids)

        results: dict[str, LastRun | None] = {}
        for testpoint_id in dict.fromkeys(testpoint_ids):
            row = details.get(testpoint_id)
            if row is None:
                results[testpoint_id] = None
                continue
            results[testpoint_id] = LastRun(
                revision_ver=int(row["revision_ver"]),
                content_hash=row["content_hash"],
                status=str(row["status"]),
                run_at=str(row["run_at"] or ""),
                duration_ms=(
                    int(row["duration_ms"])
                    if row["duration_ms"] is not None
                    else None
                ),
                project_version=row["project_version"],
            )
        return results

    def get_duration_stats(
        self,
        project_id: str,
        testpoint_ids: Sequence[str],
        window_days: int = 30,
    ) -> dict[str, DurationStat]:
        """窗口内耗时样本的中位数。

        只统计窗口内**真正跑完**的执行（`SUCCEEDED` / `FAILED`）；
        中断的执行没有证据，不参与估计。没有样本时 ``samples=0``。
        """

        since = utc_now() - timedelta(days=max(0.0, float(window_days)))
        with self._uow_factory(project_id) as uow:
            samples = uow.runs.duration_samples(testpoint_ids, since=since)

        stats: dict[str, DurationStat] = {}
        for testpoint_id in dict.fromkeys(testpoint_ids):
            values = samples.get(testpoint_id, [])
            stats[testpoint_id] = DurationStat(
                median_ms=float(median(values)) if values else 0.0,
                samples=len(values),
            )
        return stats
