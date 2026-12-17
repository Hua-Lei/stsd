'''失败研判的 HTTP 路由。'''

from __future__ import annotations

from fastapi import APIRouter, Query

from stsd.api.deps import ContextDep, ProjectMemberDep
from stsd.api.schemas import (
    ERROR_RESPONSES,
    AddVerificationRequest,
    AssistAnalysisRequest,
    CreateAnalysisRequest,
    EvidenceRefRequest,
    UpdateAnalysisRequest,
)
from stsd.task.analysis import (
    AddRegressionVerification,
    AnalysisAssistView,
    AnalysisSummary,
    AnalysisView,
    AssistAnalysis,
    ConfirmAnalysis,
    CreateAnalysis,
    DefectReportView,
    EvidenceRef,
    ExportAnalysis,
    ExportResultView,
    GenerateRunReport,
    GetAnalysis,
    GetDefectReport,
    GetRunReport,
    GetRunReportStatus,
    ListAnalyses,
    ReopenAnalysis,
    RunReportStatusView,
    RunReportView,
    UpdateAnalysis,
)

router = APIRouter(
    prefix='/api', tags=['analysis'], responses=ERROR_RESPONSES
)


@router.post(
    '/projects/{project_id}/analyses', status_code=201
)
def create_analysis(
    project_id: str,
    payload: CreateAnalysisRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisView:
    return context.task.analysis.create_analysis(
        CreateAnalysis(
            project_id=project_id,
            actor_id=actor,
            run_id=payload.run_id,
            testpoint_id=payload.testpoint_id,
            revision_ver=payload.revision_ver,
            category=payload.category,
            basis=payload.basis,
            suggested_category=payload.suggested_category,
            model_analysis=payload.model_analysis,
            evidence=_evidence(payload.evidence),
            expected=payload.expected,
            actual=payload.actual,
            repro_steps=payload.repro_steps,
            environment=payload.environment,
        )
    )


@router.get('/projects/{project_id}/analyses')
def list_analyses(
    project_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
    run_id: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
) -> list[AnalysisSummary]:
    return context.task.analysis.list_analyses(
        ListAnalyses(
            project_id=project_id,
            run_id=run_id,
            task_id=task_id,
            category=category,
            status=status,
            limit=limit,
        )
    )


@router.post(
    '/projects/{project_id}/analyses/assist'
)
def assist_analysis(
    project_id: str,
    payload: AssistAnalysisRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisAssistView:
    return context.task.analysis.assist_analysis(
        AssistAnalysis(
            project_id=project_id,
            actor_id=actor,
            run_id=payload.run_id,
            testpoint_id=payload.testpoint_id,
            revision_ver=payload.revision_ver,
        )
    )


@router.get(
    '/projects/{project_id}/analyses/{analysis_id}'
)
def get_analysis(
    project_id: str,
    analysis_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisView:
    return context.task.analysis.get_analysis(
        GetAnalysis(project_id=project_id, analysis_id=analysis_id)
    )


@router.put(
    '/projects/{project_id}/analyses/{analysis_id}'
)
def update_analysis(
    project_id: str,
    analysis_id: str,
    payload: UpdateAnalysisRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisView:
    return context.task.analysis.update_analysis(
        UpdateAnalysis(
            project_id=project_id,
            actor_id=actor,
            analysis_id=analysis_id,
            category=payload.category,
            basis=payload.basis,
            suggested_category=payload.suggested_category,
            model_analysis=payload.model_analysis,
            evidence=_evidence(payload.evidence),
            expected=payload.expected,
            actual=payload.actual,
            repro_steps=payload.repro_steps,
            environment=payload.environment,
        )
    )


@router.post(
    '/projects/{project_id}/analyses/{analysis_id}/confirm'
)
def confirm_analysis(
    project_id: str,
    analysis_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisView:
    return context.task.analysis.confirm_analysis(
        ConfirmAnalysis(
            project_id=project_id,
            actor_id=actor,
            analysis_id=analysis_id,
        )
    )


@router.post(
    '/projects/{project_id}/analyses/{analysis_id}/verifications',
    status_code=201,
)
def add_regression_verification(
    project_id: str,
    analysis_id: str,
    payload: AddVerificationRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisView:
    return context.task.analysis.add_regression_verification(
        AddRegressionVerification(
            project_id=project_id,
            actor_id=actor,
            analysis_id=analysis_id,
            run_id=payload.run_id,
            note=payload.note,
        )
    )


@router.post(
    '/projects/{project_id}/analyses/{analysis_id}/reopen'
)
def reopen_analysis(
    project_id: str,
    analysis_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> AnalysisView:
    return context.task.analysis.reopen_analysis(
        ReopenAnalysis(
            project_id=project_id,
            actor_id=actor,
            analysis_id=analysis_id,
        )
    )


@router.post(
    '/projects/{project_id}/analyses/{analysis_id}/export'
)
def export_analysis(
    project_id: str,
    analysis_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> ExportResultView:
    return context.task.analysis.export_analysis(
        ExportAnalysis(
            project_id=project_id,
            actor_id=actor,
            analysis_id=analysis_id,
        )
    )


@router.get(
    '/projects/{project_id}/analyses/{analysis_id}/report'
)
def get_defect_report(
    project_id: str,
    analysis_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> DefectReportView:
    return context.task.analysis.get_defect_report(
        GetDefectReport(
            project_id=project_id, analysis_id=analysis_id
        )
    )


@router.get(
    '/projects/{project_id}/runs/{run_id}/analysis-report/status'
)
def get_run_report_status(
    project_id: str,
    run_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> RunReportStatusView:
    return context.task.analysis.get_run_report_status(
        GetRunReportStatus(project_id=project_id, run_id=run_id)
    )


@router.get(
    '/projects/{project_id}/runs/{run_id}/analysis-report'
)
def get_run_report(
    project_id: str,
    run_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> RunReportView:
    return context.task.analysis.get_run_report(
        GetRunReport(project_id=project_id, run_id=run_id)
    )


@router.post(
    '/projects/{project_id}/runs/{run_id}/analysis-report'
)
def generate_run_report(
    project_id: str,
    run_id: str,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> RunReportView:
    return context.task.analysis.generate_run_report(
        GenerateRunReport(
            project_id=project_id,
            actor_id=actor,
            run_id=run_id,
        )
    )


def _evidence(
    items: list[EvidenceRefRequest],
) -> tuple[EvidenceRef, ...]:
    return tuple(
        EvidenceRef.from_values(
            item.kind,
            label=item.label,
            check_name=item.check_name,
            trace_index=item.trace_index,
            excerpt=item.excerpt,
            note=item.note,
        )
        for item in items
    )
