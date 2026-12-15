"""失败研判子模块的读模型。"""

from __future__ import annotations

from dataclasses import dataclass

from ...common import to_iso
from ..domain.model import (
    AnalysisCategory,
    EvidenceRef,
    FailureAnalysis,
    RegressionVerification,
)
from ..ports import AnalysisSuggestion


@dataclass(frozen=True)
class EvidenceRefView:
    kind: str
    label: str
    check_name: str
    trace_index: int | None
    excerpt: str
    note: str


@dataclass(frozen=True)
class DefectReportView:
    analysis_id: str
    run_id: str
    task_id: str
    testpoint_id: str
    revision_ver: int
    testpoint_name: str
    expected: str
    actual: str
    repro_steps: str
    version: str
    environment: str
    evidence: tuple[EvidenceRefView, ...]


@dataclass(frozen=True)
class AnalysisAssistView:
    category: str | None
    basis: str
    model_analysis: str
    expected: str
    actual: str
    repro_steps: str
    environment: str


@dataclass(frozen=True)
class ExportResultView:
    file_name: str
    file_path: str
    exported_at: str
    content: str


@dataclass(frozen=True)
class AnalysisSummary:
    analysis_id: str
    project_id: str
    run_id: str
    task_id: str
    testpoint_id: str
    revision_ver: int
    testpoint_name: str
    result_status: str
    category: str | None
    status: str
    updated_by: str
    updated_at: str | None
    confirmed_by: str | None
    confirmed_at: str | None


@dataclass(frozen=True)
class RegressionVerificationView:
    verification_id: str
    verify_run_id: str
    verify_task_id: str
    verify_project_version: str
    verify_env_name: str
    verify_target_version: str
    verify_target_base_url: str
    verify_revision_ver: int
    verify_result_status: str
    conclusion: str
    note: str
    verified_by: str
    verified_at: str | None


@dataclass(frozen=True)
class AnalysisView(AnalysisSummary):
    task_name: str
    project_version: str
    target_base_url: str
    basis: str
    suggested_category: str | None
    model_analysis: str
    evidence: tuple[EvidenceRefView, ...]
    defect: DefectReportView | None
    created_by: str
    created_at: str | None
    export: ExportResultView | None = None
    export_error: str | None = None
    verifications: tuple[RegressionVerificationView, ...] = ()


@dataclass(frozen=True)
class PendingTriageView:
    """一条尚未确认研判的未通过结果。"""

    testpoint_id: str
    revision_ver: int
    testpoint_name: str
    result_status: str
    reason: str


@dataclass(frozen=True)
class RunReportStatusView:
    """运行级 AI 报告的可用状态；用于前端决定提示或生成。"""

    project_id: str
    run_id: str
    required_count: int
    confirmed_count: int
    pending: tuple[PendingTriageView, ...]
    has_report: bool
    generated_by: str | None
    generated_at: str | None
    stale: bool


@dataclass(frozen=True)
class RunReportView:
    project_id: str
    run_id: str
    task_id: str
    file_name: str
    content: str
    generated_by: str
    generated_at: str | None
    stale: bool


def summary(analysis: FailureAnalysis) -> AnalysisSummary:
    return AnalysisSummary(
        analysis_id=analysis.analysis_id,
        project_id=analysis.project_id,
        run_id=analysis.run_id,
        task_id=analysis.task_id,
        testpoint_id=analysis.testpoint_id,
        revision_ver=analysis.revision_ver,
        testpoint_name=analysis.testpoint_name,
        result_status=analysis.result_status,
        category=analysis.category.value if analysis.category else None,
        status=analysis.status.value,
        updated_by=analysis.updated_by,
        updated_at=to_iso(analysis.updated_at),
        confirmed_by=analysis.confirmed_by,
        confirmed_at=to_iso(analysis.confirmed_at),
    )


def detail(analysis: FailureAnalysis) -> AnalysisView:
    head = summary(analysis)
    evidence = _evidence_views(analysis.evidence)
    return AnalysisView(
        **{
            name: getattr(head, name)
            for name in AnalysisSummary.__dataclass_fields__
        },
        task_name=analysis.task_name,
        project_version=analysis.project_version,
        target_base_url=analysis.target_base_url,
        basis=analysis.basis,
        suggested_category=(
            analysis.suggested_category.value
            if analysis.suggested_category
            else None
        ),
        model_analysis=analysis.model_analysis,
        evidence=evidence,
        defect=(
            defect_report(analysis)
            if analysis.category is AnalysisCategory.PRODUCT_DEFECT
            else None
        ),
        created_by=analysis.created_by,
        created_at=to_iso(analysis.created_at),
        verifications=tuple(
            RegressionVerificationView(
                verification_id=item.verification_id,
                verify_run_id=item.verify_run_id,
                verify_task_id=item.verify_task_id,
                verify_project_version=item.verify_project_version,
                verify_env_name=item.verify_env_name,
                verify_target_version=item.verify_target_version,
                verify_target_base_url=item.verify_target_base_url,
                verify_revision_ver=item.verify_revision_ver,
                verify_result_status=item.verify_result_status,
                conclusion=item.conclusion,
                note=item.note,
                verified_by=item.verified_by,
                verified_at=to_iso(item.verified_at),
            )
            for item in analysis.verifications
        ),
    )


def defect_report(analysis: FailureAnalysis) -> DefectReportView:
    return DefectReportView(
        analysis_id=analysis.analysis_id,
        run_id=analysis.run_id,
        task_id=analysis.task_id,
        testpoint_id=analysis.testpoint_id,
        revision_ver=analysis.revision_ver,
        testpoint_name=analysis.testpoint_name,
        expected=analysis.expected,
        actual=analysis.actual,
        repro_steps=analysis.repro_steps,
        version=analysis.project_version,
        environment=analysis.environment,
        evidence=_evidence_views(analysis.evidence),
    )


def assist(suggestion: AnalysisSuggestion) -> AnalysisAssistView:
    return AnalysisAssistView(
        category=suggestion.category,
        basis=suggestion.basis,
        model_analysis=suggestion.model_analysis,
        expected=suggestion.expected,
        actual=suggestion.actual,
        repro_steps=suggestion.repro_steps,
        environment=suggestion.environment,
    )


def _evidence_views(
    evidence: tuple[EvidenceRef, ...],
) -> tuple[EvidenceRefView, ...]:
    return tuple(
        EvidenceRefView(
            kind=item.kind,
            label=item.label,
            check_name=item.check_name,
            trace_index=item.trace_index,
            excerpt=item.excerpt,
            note=item.note,
        )
        for item in evidence
    )
