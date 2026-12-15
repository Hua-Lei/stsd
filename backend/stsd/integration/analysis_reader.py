"""失败研判读取执行结果的适配。

结果子模块按 ``run_id`` 查询，不保存项目归属；这里通过任务读接口确认
运行所属项目。读不到或不属于该项目时折叠为 ``None``。
"""

from __future__ import annotations

from collections.abc import Callable

from stsd.access import AccessApp, AccessError, GetProject
from stsd.shared.execution import HttpTrace
from stsd.task.analysis import ResultSnapshot, RunEvidenceReader
from stsd.task.planning import TaskView
from stsd.task.results import (
    GetRevisionTraces,
    GetRun,
    ResultError,
    ResultsApp,
)


class ResultsAnalysisReader(RunEvidenceReader):
    def __init__(
        self,
        results: ResultsApp,
        get_task_detail: Callable[[str], TaskView | None],
    ) -> None:
        self._results = results
        self._get_task_detail = get_task_detail

    def get_result(
        self,
        project_id: str,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
    ) -> ResultSnapshot | None:
        for item in self.get_results(project_id, run_id) or ():
            if (
                item.testpoint_id == testpoint_id
                and item.revision_ver == revision_ver
            ):
                return item
        return None

    def get_results(
        self, project_id: str, run_id: str
    ) -> tuple[ResultSnapshot, ...] | None:
        try:
            run = self._results.get_run(GetRun(run_id=run_id))
        except ResultError:
            return None
        task = self._get_task_detail(run.task_id)
        if task is None or task.project_id != project_id:
            return None
        return tuple(
            ResultSnapshot(
                run_id=run.run_id,
                task_id=run.task_id,
                task_name=run.task_name or run.task_id,
                project_version=run.project_version,
                target_base_url=run.target_base_url,
                testpoint_id=result.testpoint_id,
                revision_ver=result.revision_ver,
                testpoint_name=result.testpoint_name,
                status=result.status,
                output=result.output,
                checks=tuple(result.checks),
                trace_count=result.trace_count,
                duration_ms=result.duration_ms,
                received_at=run.received_at,
                env_name=run.env_name,
                target_version=run.target_version,
            )
            for result in run.results
        )

    def get_traces(
        self,
        project_id: str,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
    ) -> tuple[HttpTrace, ...]:
        if (
            self.get_result(
                project_id, run_id, testpoint_id, revision_ver
            )
            is None
        ):
            return ()
        try:
            traces = self._results.get_revision_traces(
                GetRevisionTraces(
                    run_id=run_id,
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                )
            )
        except ResultError:
            return ()
        return tuple(traces)


class AccessAnalysisProjectNameReader:
    def __init__(self, access: AccessApp) -> None:
        self._access = access

    def get_name(self, project_id: str) -> str | None:
        try:
            project = self._access.get_project(
                GetProject(project_id=project_id)
            )
        except AccessError:
            return None
        return project.name
