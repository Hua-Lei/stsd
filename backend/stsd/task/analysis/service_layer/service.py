"""失败研判的应用层：保存人工判定，并提供只读查询。

研判不重新判断执行结论；创建时只从结果读端口确认结果存在、属于当前项目
且不是通过状态，并把展示所需的执行快照写在研判记录上。确认后的记录由领域
对象冻结，修改必须先撤回确认。
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from ...common import new_id
from ..command import (
    AssistAnalysis,
    ConfirmAnalysis,
    CreateAnalysis,
    GetAnalysis,
    GetDefectReport,
    ListAnalyses,
    ReopenAnalysis,
    UpdateAnalysis,
)
from ..domain.errors import (
    AnalysisNotFound,
    DuplicateAnalysis,
    InvalidArgument,
    ModelAssistFailed,
    NotADefect,
    ResultNotFound,
    ResultNotTriageable,
)
from ..domain.model import (
    AnalysisCategory,
    AnalysisStatus,
    FailureAnalysis,
    TRIAGEABLE_STATUSES,
)
from ..ports import (
    AnalysisAssistRequest,
    AnalysisAssistant,
    RunEvidenceReader,
)
from . import views
from .unit_of_work import AbstractUnitOfWork


def create_analysis(
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    command: CreateAnalysis,
) -> views.AnalysisView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.run_id, "run_id")
    _require_text(command.testpoint_id, "testpoint_id")
    _require_revision(command.revision_ver)

    snapshot = evidence.get_result(
        command.project_id,
        command.run_id,
        command.testpoint_id,
        command.revision_ver,
    )
    if snapshot is None:
        raise ResultNotFound(
            command.run_id, command.testpoint_id, command.revision_ver
        )
    if snapshot.status not in TRIAGEABLE_STATUSES:
        raise ResultNotTriageable(snapshot.status)

    with uow:
        if (
            uow.analyses.get_by_result(
                command.run_id,
                command.testpoint_id,
                command.revision_ver,
            )
            is not None
        ):
            raise DuplicateAnalysis(
                command.run_id,
                command.testpoint_id,
                command.revision_ver,
            )
        analysis = FailureAnalysis.create(
            analysis_id=new_id("analysis"),
            project_id=command.project_id,
            run_id=command.run_id,
            task_id=snapshot.task_id,
            testpoint_id=command.testpoint_id,
            revision_ver=command.revision_ver,
            task_name=snapshot.task_name,
            project_version=snapshot.project_version,
            target_base_url=snapshot.target_base_url,
            testpoint_name=snapshot.testpoint_name,
            result_status=snapshot.status,
            actor_id=command.actor_id,
            category=command.category,
            basis=command.basis,
            suggested_category=command.suggested_category,
            model_analysis=command.model_analysis,
            evidence=command.evidence,
            expected=command.expected,
            actual=command.actual,
            repro_steps=command.repro_steps,
            environment=command.environment,
        )
        try:
            uow.analyses.add(analysis)
            uow.commit()
        except IntegrityError as exc:
            uow.rollback()
            raise DuplicateAnalysis(
                command.run_id,
                command.testpoint_id,
                command.revision_ver,
            ) from exc
        return views.detail(analysis)


def assist_analysis(
    evidence: RunEvidenceReader,
    assistant: AnalysisAssistant | None,
    command: AssistAnalysis,
) -> views.AnalysisAssistView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.run_id, "run_id")
    _require_text(command.testpoint_id, "testpoint_id")
    _require_revision(command.revision_ver)
    snapshot = evidence.get_result(
        command.project_id,
        command.run_id,
        command.testpoint_id,
        command.revision_ver,
    )
    if snapshot is None:
        raise ResultNotFound(
            command.run_id, command.testpoint_id, command.revision_ver
        )
    if snapshot.status not in TRIAGEABLE_STATUSES:
        raise ResultNotTriageable(snapshot.status)
    if assistant is None:
        raise ModelAssistFailed("model assistant is not configured")
    suggestion = assistant.suggest(
        AnalysisAssistRequest(
            project_id=command.project_id,
            actor_id=command.actor_id,
            result=snapshot,
        )
    )
    return views.assist(suggestion)


def update_analysis(
    uow: AbstractUnitOfWork, command: UpdateAnalysis
) -> views.AnalysisView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        analysis = _get(uow, command.analysis_id, command.project_id)
        analysis.update_content(
            actor_id=command.actor_id,
            category=command.category,
            basis=command.basis,
            suggested_category=command.suggested_category,
            model_analysis=command.model_analysis,
            evidence=command.evidence,
            expected=command.expected,
            actual=command.actual,
            repro_steps=command.repro_steps,
            environment=command.environment,
        )
        uow.commit()
        return views.detail(analysis)


def confirm_analysis(
    uow: AbstractUnitOfWork, command: ConfirmAnalysis
) -> views.AnalysisView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        analysis = _get(uow, command.analysis_id, command.project_id)
        analysis.confirm(command.actor_id)
        uow.commit()
        return views.detail(analysis)


def reopen_analysis(
    uow: AbstractUnitOfWork, command: ReopenAnalysis
) -> views.AnalysisView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        analysis = _get(uow, command.analysis_id, command.project_id)
        analysis.reopen(command.actor_id)
        uow.commit()
        return views.detail(analysis)


def get_analysis(
    uow: AbstractUnitOfWork, command: GetAnalysis
) -> views.AnalysisView:
    _require_text(command.project_id, "project_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        return views.detail(
            _get(uow, command.analysis_id, command.project_id)
        )


def list_analyses(
    uow: AbstractUnitOfWork, command: ListAnalyses
) -> list[views.AnalysisSummary]:
    _require_text(command.project_id, "project_id")
    limit = _normalize_limit(command.limit)
    category = _category_filter(command.category)
    status = _status_filter(command.status)
    with uow:
        analyses = uow.analyses.list(
            command.project_id,
            run_id=command.run_id,
            task_id=command.task_id,
            category=category,
            status=status,
            limit=limit,
        )
        return [views.summary(analysis) for analysis in analyses]


def get_defect_report(
    uow: AbstractUnitOfWork, command: GetDefectReport
) -> views.DefectReportView:
    _require_text(command.project_id, "project_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        analysis = _get(uow, command.analysis_id, command.project_id)
        if analysis.category is not AnalysisCategory.PRODUCT_DEFECT:
            raise NotADefect()
        return views.defect_report(analysis)


def _get(
    uow: AbstractUnitOfWork, analysis_id: str, project_id: str
) -> FailureAnalysis:
    analysis = uow.analyses.get(analysis_id, project_id)
    if analysis is None:
        raise AnalysisNotFound(analysis_id)
    return analysis


def _normalize_limit(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
        or value > 1000
    ):
        raise InvalidArgument("limit must be between 1 and 1000")
    return value


def _category_filter(value: object) -> AnalysisCategory | None:
    if value is None:
        return None
    try:
        return AnalysisCategory(value)
    except (TypeError, ValueError) as exc:
        raise InvalidArgument(f"unknown category {value!r}") from exc


def _status_filter(value: object) -> AnalysisStatus | None:
    if value is None:
        return None
    try:
        return AnalysisStatus(value)
    except (TypeError, ValueError) as exc:
        raise InvalidArgument(f"unknown status {value!r}") from exc


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f"{field_name} must not be empty")
    return value


def _require_revision(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
    ):
        raise InvalidArgument("revision_ver must be a positive integer")
    return value
