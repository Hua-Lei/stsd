"""执行结果仓储：取/存 ``RunRecord``，不做业务判断。"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.model import RunRecord
from .orm import runs


class RunRepository(Protocol):
    def get(self, run_id: str) -> RunRecord | None: ...

    def add(self, run: RunRecord) -> None: ...

    def list_runs(
        self, task_id: str | None, limit: int
    ) -> list[RunRecord]: ...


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
