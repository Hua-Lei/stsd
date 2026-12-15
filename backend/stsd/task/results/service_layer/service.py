"""结果子模块的应用层：保存事件交回的结果，并提供只读查询。

这里唯一的写操作是 ``record_task_results``。它不推断执行状态、不生成
计划快照、不把保存失败改写成另一种业务结论；事件是什么就保存什么。
"""

from __future__ import annotations

from stsd.shared.execution import HttpTrace

from ..command import (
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
    with uow:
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
