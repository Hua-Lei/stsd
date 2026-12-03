'''Agent 运行记录端口的结果子模块适配。

结果子模块只按 ``run_id`` 或 ``task_id`` 查询，不持有项目归属；项目过滤
在这里通过任务读接口检查 ``TaskView.project_id`` 完成。结果子模块报不出
执行记录时折叠为"读不到"。
'''

from __future__ import annotations

from collections.abc import Callable

from stsd.agent.ports import RunReader
from stsd.agent.records import RunDetail, RunResult, RunSummary
from stsd.task.planning import TaskView
from stsd.task.results import (
    GetRun,
    ListRuns,
    ResultError,
    ResultsApp,
    RevisionResultView,
)
from stsd.task.results import (
    RunSummary as ResultsRunSummary,
)


class ResultsAgentRunReader(RunReader):
    '''用结果子模块的读接口实现 ``RunReader``。'''

    def __init__(
        self,
        results: ResultsApp,
        get_task_detail: Callable[[str], TaskView | None],
    ) -> None:
        self._results = results
        self._get_task_detail = get_task_detail

    def get_run(self, project_id: str, run_id: str) -> RunDetail | None:
        try:
            run = self._results.get_run(GetRun(run_id=run_id))
        except ResultError:
            return None
        if not self._belongs(run.task_id, project_id):
            return None
        return RunDetail(
            run_id=run.run_id,
            task_id=run.task_id,
            received_at=run.received_at,
            counts=dict(run.counts),
            results=tuple(_run_result(item) for item in run.results),
        )

    def list_runs(
        self,
        project_id: str,
        task_id: str | None = None,
        limit: int = 50,
    ) -> tuple[RunSummary, ...]:
        try:
            runs = self._results.list_runs(
                ListRuns(task_id=task_id, limit=limit)
            )
        except ResultError:
            return ()
        owners: dict[str, bool] = {}
        summaries: list[RunSummary] = []
        for run in runs:
            belongs = owners.get(run.task_id)
            if belongs is None:
                belongs = self._belongs(run.task_id, project_id)
                owners[run.task_id] = belongs
            if belongs:
                summaries.append(_run_summary(run))
        return tuple(summaries)

    def _belongs(self, task_id: str, project_id: str) -> bool:
        task = self._get_task_detail(task_id)
        return task is not None and task.project_id == project_id


def _run_summary(run: ResultsRunSummary) -> RunSummary:
    return RunSummary(
        run_id=run.run_id,
        task_id=run.task_id,
        received_at=run.received_at,
        counts=dict(run.counts),
    )


def _run_result(result: RevisionResultView) -> RunResult:
    return RunResult(
        testpoint_id=result.testpoint_id,
        revision_ver=result.revision_ver,
        status=result.status,
        output=result.output,
        duration_ms=result.duration_ms,
    )
