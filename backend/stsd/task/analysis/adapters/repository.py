"""失败研判仓储：按项目读取与保存研判记录，不做业务判断。"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.model import (
    AnalysisCategory,
    AnalysisStatus,
    FailureAnalysis,
    RunAnalysisReport,
)
from .orm import failure_analyses, run_analysis_reports


class AnalysisRepository(Protocol):
    def get(
        self, analysis_id: str, project_id: str
    ) -> FailureAnalysis | None: ...

    def get_by_result(
        self, run_id: str, testpoint_id: str, revision_ver: int
    ) -> FailureAnalysis | None: ...

    def add(self, analysis: FailureAnalysis) -> None: ...

    def list(
        self,
        project_id: str,
        *,
        run_id: str | None,
        task_id: str | None,
        category: AnalysisCategory | None,
        status: AnalysisStatus | None,
        limit: int,
    ) -> list[FailureAnalysis]: ...

    def list_for_run(
        self, project_id: str, run_id: str
    ) -> list[FailureAnalysis]: ...

    def get_report(
        self, project_id: str, run_id: str
    ) -> RunAnalysisReport | None: ...

    def save_report(self, report: RunAnalysisReport) -> None: ...


class SqlAlchemyAnalysisRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(
        self, analysis_id: str, project_id: str
    ) -> FailureAnalysis | None:
        return self._session.scalars(
            select(FailureAnalysis).where(
                failure_analyses.c.analysis_id == analysis_id,
                failure_analyses.c.project_id == project_id,
            )
        ).one_or_none()

    def get_by_result(
        self, run_id: str, testpoint_id: str, revision_ver: int
    ) -> FailureAnalysis | None:
        return self._session.scalars(
            select(FailureAnalysis).where(
                failure_analyses.c.run_id == run_id,
                failure_analyses.c.testpoint_id == testpoint_id,
                failure_analyses.c.revision_ver == revision_ver,
            )
        ).one_or_none()

    def add(self, analysis: FailureAnalysis) -> None:
        self._session.add(analysis)
        self._session.flush()

    def list(
        self,
        project_id: str,
        *,
        run_id: str | None,
        task_id: str | None,
        category: AnalysisCategory | None,
        status: AnalysisStatus | None,
        limit: int,
    ) -> list[FailureAnalysis]:
        statement = (
            select(FailureAnalysis)
            .where(failure_analyses.c.project_id == project_id)
            .order_by(
                failure_analyses.c.updated_at.desc(),
                failure_analyses.c.analysis_id,
            )
            .limit(limit)
        )
        if run_id is not None:
            statement = statement.where(failure_analyses.c.run_id == run_id)
        if task_id is not None:
            statement = statement.where(failure_analyses.c.task_id == task_id)
        if category is not None:
            statement = statement.where(
                failure_analyses.c.category == category
            )
        if status is not None:
            statement = statement.where(failure_analyses.c.status == status)
        return list(self._session.scalars(statement))

    def list_for_run(
        self, project_id: str, run_id: str
    ) -> list[FailureAnalysis]:
        return list(
            self._session.scalars(
                select(FailureAnalysis)
                .where(
                    failure_analyses.c.project_id == project_id,
                    failure_analyses.c.run_id == run_id,
                )
                .order_by(
                    failure_analyses.c.testpoint_id,
                    failure_analyses.c.revision_ver,
                )
            )
        )

    def get_report(
        self, project_id: str, run_id: str
    ) -> RunAnalysisReport | None:
        return self._session.scalars(
            select(RunAnalysisReport).where(
                run_analysis_reports.c.project_id == project_id,
                run_analysis_reports.c.run_id == run_id,
            )
        ).one_or_none()

    def save_report(self, report: RunAnalysisReport) -> None:
        self._session.merge(report)
        self._session.flush()
