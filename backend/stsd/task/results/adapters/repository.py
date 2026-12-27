"""执行结果仓储：取/存 ``RunRecord`` 与按需读取的 HTTP 证据，不做业务判断。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from stsd.shared.execution import (
    OUTCOME_KINDS,
    HttpTrace,
    classify_revision_outcome,
)

from ...common import to_iso
from ..domain.model import RunRecord
from ..service_layer.views import RunSummary
from .orm import run_result_evidence, run_results, runs


class RunRepository(Protocol):
    def get(self, run_id: str) -> RunRecord | None: ...

    def add(self, run: RunRecord) -> None: ...

    def list_runs(
        self,
        task_id: str | None,
        limit: int,
        task_ids: Sequence[str] | None = None,
    ) -> list[RunRecord]: ...

    def add_traces(
        self,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
        traces: Sequence[HttpTrace],
    ) -> None: ...

    def get_traces(
        self, run_id: str, testpoint_id: str, revision_ver: int
    ) -> tuple[HttpTrace, ...]: ...


class SqlAlchemyRunRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, run_id: str) -> RunRecord | None:
        return self._session.get(RunRecord, run_id)

    def add(self, run: RunRecord) -> None:
        self._session.add(run)
        self._session.flush()

    def list_runs(
        self,
        task_id: str | None,
        limit: int,
        task_ids: Sequence[str] | None = None,
    ) -> list[RunRecord]:
        if task_ids is not None and not task_ids:
            return []
        stmt = (
            select(RunRecord)
            .order_by(runs.c.received_at.desc(), runs.c.run_id)
            .limit(limit)
        )
        if task_id is not None:
            stmt = stmt.where(runs.c.task_id == task_id)
        elif task_ids is not None:
            stmt = stmt.where(runs.c.task_id.in_(task_ids))
        return list(self._session.scalars(stmt))

    def list_run_summaries(
        self,
        task_id: str | None,
        limit: int,
        task_ids: Sequence[str] | None = None,
    ) -> list[RunSummary]:
        '''仅查 runs 主表并按状态聚合计数，避免列表查询拉取大文本 output/checks。'''

        if task_ids is not None and not task_ids:
            return []
        stmt = (
            select(
                runs.c.run_id,
                runs.c.task_id,
                runs.c.task_name,
                runs.c.project_version,
                runs.c.received_at,
                runs.c.target_base_url,
                runs.c.env_name,
                runs.c.target_version,
            )
            .order_by(runs.c.received_at.desc(), runs.c.run_id)
            .limit(limit)
        )
        if task_id is not None:
            stmt = stmt.where(runs.c.task_id == task_id)
        elif task_ids is not None:
            stmt = stmt.where(runs.c.task_id.in_(task_ids))
        run_rows = list(self._session.execute(stmt))
        if not run_rows:
            return []

        run_ids = [row.run_id for row in run_rows]
        counts_map: dict[str, dict[str, int]] = {
            rid: {
                "total": 0,
                "passed": 0,
                "failed": 0,
                "error": 0,
                "not_run": 0,
            }
            for rid in run_ids
        }
        outcomes_map: dict[str, dict[str, int]] = {
            rid: {
                "business_success": 0,
                "business_rejected": 0,
                "timeout": 0,
                "connection_error": 0,
                "assertion_failed": 0,
                "execution_error": 0,
                "not_run": 0,
            }
            for rid in run_ids
        }
        agg_rows = self._session.execute(
            select(
                run_results.c.run_id,
                run_results.c.status,
                run_results.c.outcome_kind,
                func.count(),
            )
            .where(run_results.c.run_id.in_(run_ids))
            .group_by(
                run_results.c.run_id,
                run_results.c.status,
                run_results.c.outcome_kind,
            )
        )
        for rid, status, outcome_kind, n in agg_rows:
            status_val = status.value if hasattr(status, "value") else str(status)
            bucket = counts_map[rid]
            bucket["total"] += n
            bucket[status_val] = bucket.get(status_val, 0) + n
            kind = (
                outcome_kind
                if isinstance(outcome_kind, str) and outcome_kind in OUTCOME_KINDS
                else classify_revision_outcome(status_val)
            )
            out_bucket = outcomes_map[rid]
            out_bucket[kind] = out_bucket.get(kind, 0) + n

        return [
            RunSummary(
                run_id=row.run_id,
                task_id=row.task_id,
                task_name=row.task_name,
                project_version=row.project_version,
                received_at=to_iso(row.received_at),
                counts=counts_map[row.run_id],
                target_base_url=row.target_base_url,
                env_name=row.env_name,
                target_version=row.target_version,
                outcome_counts=outcomes_map[row.run_id],
            )
            for row in run_rows
        ]

    def add_traces(
        self,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
        traces: Sequence[HttpTrace],
    ) -> None:
        self._session.execute(
            insert(run_result_evidence).values(
                run_id=run_id,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                http_traces_json=tuple(traces),
            )
        )

    def get_traces(
        self, run_id: str, testpoint_id: str, revision_ver: int
    ) -> tuple[HttpTrace, ...]:
        traces = self._session.execute(
            select(run_result_evidence.c.http_traces_json).where(
                run_result_evidence.c.run_id == run_id,
                run_result_evidence.c.testpoint_id == testpoint_id,
                run_result_evidence.c.revision_ver == revision_ver,
            )
        ).scalar_one_or_none()
        return () if traces is None else traces
