"""失败研判的应用层：保存人工判定，并提供只读查询。

研判不重新判断执行结论；创建时只从结果读端口确认结果存在、属于当前项目
且不是通过状态，并把展示所需的执行快照写在研判记录上。确认后的记录由领域
对象冻结，修改必须先撤回确认。
"""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy.exc import IntegrityError

from ...common import new_id, to_iso, utc_now
from ..command import (
    AddRegressionVerification,
    AssistAnalysis,
    ConfirmAnalysis,
    CreateAnalysis,
    ExportAnalysis,
    GenerateRunReport,
    GetAnalysis,
    GetDefectReport,
    GetRunReport,
    GetRunReportStatus,
    ListAnalyses,
    ReopenAnalysis,
    UpdateAnalysis,
)
from ..domain.errors import (
    AnalysisNotFound,
    DuplicateAnalysis,
    DuplicateVerification,
    ExportFailed,
    InvalidArgument,
    ModelAssistFailed,
    NotADefect,
    ResultNotFound,
    ResultNotTriageable,
    RunNotFound,
    RunReportNotFound,
    TriageIncomplete,
)
from ..domain.model import (
    AnalysisCategory,
    AnalysisStatus,
    FailureAnalysis,
    RegressionVerification,
    ReportBasisItem,
    RunAnalysisReport,
    TRIAGEABLE_STATUSES,
    VerificationConclusion,
)
from ..ports import (
    AnalysisAssistRequest,
    AnalysisAssistant,
    AnalysisExporter,
    ProjectNameReader,
    RunEvidenceReader,
    RunReportAssistant,
    RunReportRequest,
    ResultSnapshot,
    VersionScopeReader,
)
from . import markdown, views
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
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    exporter: AnalysisExporter | None,
    project_names: ProjectNameReader | None,
    command: ConfirmAnalysis,
) -> views.AnalysisView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        analysis = _get(uow, command.analysis_id, command.project_id)
        analysis.confirm(command.actor_id)
        uow.commit()
        view = views.detail(analysis)
    try:
        exported = _export_view(
            view, evidence, exporter, project_names, mode="auto"
        )
    except ExportFailed as exc:
        return replace(view, export_error=exc.message)
    return replace(view, export=exported)


def export_analysis(
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    exporter: AnalysisExporter | None,
    project_names: ProjectNameReader | None,
    command: ExportAnalysis,
) -> views.ExportResultView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.analysis_id, "analysis_id")
    with uow:
        view = views.detail(
            _get(uow, command.analysis_id, command.project_id)
        )
    return _export_view(
        view, evidence, exporter, project_names, mode="manual"
    )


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


def add_regression_verification(
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    command: AddRegressionVerification,
) -> views.AnalysisView:
    """把一次回归 Run 登记为已确认产品缺陷的回归验证记录。"""

    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.analysis_id, "analysis_id")
    _require_text(command.run_id, "run_id")
    if not isinstance(command.note, str):
        raise InvalidArgument("note must be a string")
    results = evidence.get_results(command.project_id, command.run_id)
    if results is None:
        raise RunNotFound(command.run_id)

    with uow:
        analysis = _get(uow, command.analysis_id, command.project_id)
        if analysis.category is not AnalysisCategory.PRODUCT_DEFECT:
            raise NotADefect()
        if analysis.status is not AnalysisStatus.CONFIRMED:
            raise InvalidArgument(
                "analysis must be confirmed before recording verification"
            )
        match = next(
            (
                item
                for item in results
                if item.testpoint_id == analysis.testpoint_id
            ),
            None,
        )
        if match is None:
            raise ResultNotFound(
                command.run_id, analysis.testpoint_id, analysis.revision_ver
            )
        if any(
            item.verify_run_id == command.run_id
            for item in analysis.verifications
        ):
            raise DuplicateVerification(analysis.analysis_id, command.run_id)

        if match.status == "passed":
            conclusion = VerificationConclusion.FIXED
        elif match.status in ("failed", "error"):
            conclusion = VerificationConclusion.STILL_FAILING
        else:
            conclusion = VerificationConclusion.INCONCLUSIVE

        verification = RegressionVerification(
            verification_id=new_id("verify"),
            verify_run_id=command.run_id,
            verify_task_id=match.task_id,
            verify_project_version=match.project_version,
            verify_env_name=match.env_name,
            verify_target_version=match.target_version,
            verify_target_base_url=match.target_base_url,
            verify_revision_ver=match.revision_ver,
            verify_result_status=match.status,
            conclusion=conclusion.value,
            note=command.note.strip(),
            verified_by=command.actor_id,
            verified_at=utc_now(),
        )
        analysis.add_verification(verification)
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


def get_run_report_status(
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    command: GetRunReportStatus,
) -> views.RunReportStatusView:
    _require_text(command.project_id, "project_id")
    _require_text(command.run_id, "run_id")
    results = evidence.get_results(command.project_id, command.run_id)
    if results is None:
        raise RunNotFound(command.run_id)
    with uow:
        analyses = uow.analyses.list_for_run(
            command.project_id, command.run_id
        )
        report = uow.analyses.get_report(
            command.project_id, command.run_id
        )
        pending = _pending_triage(results, _by_key(analyses))
        required = _triageable(results)
        stale = report is not None and (
            bool(pending)
            or _basis(analyses) != tuple(report.based_on)
        )
        return views.RunReportStatusView(
            project_id=command.project_id,
            run_id=command.run_id,
            required_count=len(required),
            confirmed_count=len(required) - len(pending),
            pending=pending,
            has_report=report is not None,
            generated_by=report.generated_by if report is not None else None,
            generated_at=(
                to_iso(report.generated_at) if report is not None else None
            ),
            stale=stale,
        )


def get_run_report(
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    command: GetRunReport,
) -> views.RunReportView:
    _require_text(command.project_id, "project_id")
    _require_text(command.run_id, "run_id")
    results = evidence.get_results(command.project_id, command.run_id)
    if results is None:
        raise RunNotFound(command.run_id)
    with uow:
        report = uow.analyses.get_report(
            command.project_id, command.run_id
        )
        if report is None:
            raise RunReportNotFound(command.run_id)
        analyses = uow.analyses.list_for_run(
            command.project_id, command.run_id
        )
        pending = _pending_triage(results, _by_key(analyses))
        stale = bool(pending) or _basis(analyses) != tuple(report.based_on)
        generated_at = to_iso(report.generated_at) or ""
        content = report.content
        if stale:
            content = markdown.with_stale_notice(
                content,
                generated_at=generated_at,
                generated_by=report.generated_by,
            )
        head = results[0] if results else None
        return views.RunReportView(
            project_id=report.project_id,
            run_id=report.run_id,
            task_id=report.task_id,
            file_name=markdown.report_file_name(
                head.task_name if head is not None else "",
                head.project_version if head is not None else "",
                report.run_id,
            ),
            content=content,
            generated_by=report.generated_by,
            generated_at=generated_at,
            stale=stale,
        )


def generate_run_report(
    uow: AbstractUnitOfWork,
    evidence: RunEvidenceReader,
    assistant: RunReportAssistant | None,
    project_names: ProjectNameReader | None,
    command: GenerateRunReport,
    version_scopes: VersionScopeReader | None = None,
) -> views.RunReportView:
    _require_text(command.project_id, "project_id")
    _require_text(command.actor_id, "actor_id")
    _require_text(command.run_id, "run_id")
    results = evidence.get_results(command.project_id, command.run_id)
    if results is None:
        raise RunNotFound(command.run_id)
    with uow:
        analyses = uow.analyses.list_for_run(
            command.project_id, command.run_id
        )
        by_key = _by_key(analyses)
        pending = _pending_triage(results, by_key)
        if pending:
            names = "、".join(
                item.testpoint_name or item.testpoint_id
                for item in pending[:5]
            )
            suffix = (
                f" 等 {len(pending)} 条"
                if len(pending) > 5
                else f"（共 {len(pending)} 条）"
            )
            raise TriageIncomplete(
                f"仍有未确认研判的用例需要先完成：{names}{suffix}"
            )
        basis = _basis(analyses)
        analysis_views = tuple(
            views.detail(by_key[(item.testpoint_id, item.revision_ver)])
            for item in results
            if item.status in TRIAGEABLE_STATUSES
        )
    if assistant is None:
        raise ModelAssistFailed("run report assistant is not configured")
    head = results[0] if results else None
    task_id = head.task_id if head is not None else (
        analyses[0].task_id if analyses else "unknown"
    )
    project_name = ""
    if project_names is not None:
        project_name = project_names.get_name(command.project_id) or ""
    project_version = head.project_version if head is not None else ""
    version_scope = (
        version_scopes.get_scope(command.project_id, project_version)
        if version_scopes is not None and project_version
        else None
    )
    content = assistant.generate(
        RunReportRequest(
            project_id=command.project_id,
            actor_id=command.actor_id,
            run_id=command.run_id,
            task_id=task_id,
            task_name=head.task_name if head is not None else "",
            project_version=project_version,
            target_base_url=(
                head.target_base_url if head is not None else ""
            ),
            received_at=head.received_at if head is not None else None,
            project_name=project_name,
            results=tuple(results),
            analyses=analysis_views,
            env_name=head.env_name if head is not None else "",
            target_version=(
                head.target_version if head is not None else ""
            ),
            version_scope=version_scope,
        )
    )
    body = content.strip() if isinstance(content, str) else ""
    if not body:
        raise ModelAssistFailed("model returned an empty run report")
    appendix = markdown.render_scope_appendix(version_scope)
    full_content = f"{body}\n\n{appendix}\n" if appendix else f"{body}\n"
    now = utc_now()
    report = RunAnalysisReport.create(
        run_id=command.run_id,
        project_id=command.project_id,
        task_id=task_id,
        content=full_content,
        generated_by=command.actor_id,
        generated_at=now,
        based_on=basis,
    )
    with uow:
        uow.analyses.save_report(report)
        uow.commit()
    return views.RunReportView(
        project_id=report.project_id,
        run_id=report.run_id,
        task_id=report.task_id,
        file_name=markdown.report_file_name(
            head.task_name if head is not None else "",
            head.project_version if head is not None else "",
            report.run_id,
        ),
        content=report.content,
        generated_by=report.generated_by,
        generated_at=to_iso(report.generated_at) or "",
        stale=False,
    )


def _export_view(
    view: views.AnalysisView,
    evidence: RunEvidenceReader,
    exporter: AnalysisExporter | None,
    project_names: ProjectNameReader | None,
    *,
    mode: str,
) -> views.ExportResultView:
    if exporter is None:
        raise ExportFailed("analysis exporter is not configured")
    try:
        snapshot = evidence.get_result(
            view.project_id,
            view.run_id,
            view.testpoint_id,
            view.revision_ver,
        )
        traces = (
            evidence.get_traces(
                view.project_id,
                view.run_id,
                view.testpoint_id,
                view.revision_ver,
            )
            if snapshot is not None
            else ()
        )
        project_name = ""
        if project_names is not None:
            project_name = project_names.get_name(view.project_id) or ""
        exported_at = utc_now()
        content = markdown.render(
            view,
            snapshot,
            traces,
            project_name=project_name,
            exported_at=exported_at,
            mode=mode,
        )
        saved = exporter.save(
            view.project_id, markdown.file_name(view), content
        )
    except ExportFailed:
        raise
    except Exception as exc:  # noqa: BLE001 - 导出失败统一折叠为业务错误
        raise ExportFailed(f"markdown export failed: {exc}") from exc
    return views.ExportResultView(
        file_name=saved.file_name,
        file_path=saved.file_path,
        exported_at=to_iso(saved.saved_at) or "",
        content=content,
    )


def _get(
    uow: AbstractUnitOfWork, analysis_id: str, project_id: str
) -> FailureAnalysis:
    analysis = uow.analyses.get(analysis_id, project_id)
    if analysis is None:
        raise AnalysisNotFound(analysis_id)
    return analysis


def _triageable(
    results: tuple[ResultSnapshot, ...],
) -> list[ResultSnapshot]:
    return [
        item for item in results if item.status in TRIAGEABLE_STATUSES
    ]


def _by_key(
    analyses: list[FailureAnalysis],
) -> dict[tuple[str, int], FailureAnalysis]:
    return {
        (analysis.testpoint_id, analysis.revision_ver): analysis
        for analysis in analyses
    }


def _pending_triage(
    results: tuple[ResultSnapshot, ...],
    analyses: dict[tuple[str, int], FailureAnalysis],
) -> tuple[views.PendingTriageView, ...]:
    pending: list[views.PendingTriageView] = []
    for item in _triageable(results):
        analysis = analyses.get((item.testpoint_id, item.revision_ver))
        if analysis is None:
            pending.append(
                views.PendingTriageView(
                    testpoint_id=item.testpoint_id,
                    revision_ver=item.revision_ver,
                    testpoint_name=item.testpoint_name,
                    result_status=item.status,
                    reason="missing",
                )
            )
        elif analysis.status is not AnalysisStatus.CONFIRMED:
            pending.append(
                views.PendingTriageView(
                    testpoint_id=item.testpoint_id,
                    revision_ver=item.revision_ver,
                    testpoint_name=item.testpoint_name,
                    result_status=item.status,
                    reason="draft",
                )
            )
    return tuple(pending)


def _basis(
    analyses: list[FailureAnalysis],
) -> tuple[ReportBasisItem, ...]:
    return tuple(
        ReportBasisItem(
            testpoint_id=analysis.testpoint_id,
            revision_ver=analysis.revision_ver,
            analysis_id=analysis.analysis_id,
            fingerprint=analysis.fingerprint(),
        )
        for analysis in analyses
    )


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
