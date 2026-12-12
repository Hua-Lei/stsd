"""执行结果仓储：取/存 ``RunRecord`` 与按需读取的 HTTP 证据，不做业务判断。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from stsd.shared.execution import HttpTrace

from ..domain.model import RunRecord
from .orm import run_result_evidence, runs


class RunRepository(Protocol):
    def get(self, run_id: str) -> RunRecord | None: ...

    def add(self, run: RunRecord) -> None: ...

    def list_runs(
        self, task_id: str | None, limit: int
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
        self, task_id: str | None, limit: int
    ) -> list[RunRecord]:
        stmt = (
            select(RunRecord)
            .order_by(runs.c.received_at.desc(), runs.c.run_id)
            .limit(limit)
        )
        if task_id is not None:
            stmt = stmt.where(runs.c.task_id == task_id)
        return list(self._session.scalars(stmt))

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
