"""失败研判的用例入口（应用装配）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session, sessionmaker

from .command import (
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
from .ports import (
    AnalysisAssistant,
    AnalysisExporter,
    ProjectNameReader,
    RunEvidenceReader,
    RunReportAssistant,
    VersionScopeReader,
)
from .service_layer import service
from .service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from .service_layer.views import (
    AnalysisAssistView,
    AnalysisSummary,
    AnalysisView,
    DefectReportView,
    ExportResultView,
    RunReportStatusView,
    RunReportView,
)

CommandT = TypeVar("CommandT")
ResultT = TypeVar("ResultT")


@dataclass(frozen=True)
class AnalysisApp:
    """失败研判的用例入口：每个字段只接收一个命令/请求对象。"""

    create_analysis: Callable[[CreateAnalysis], AnalysisView]
    update_analysis: Callable[[UpdateAnalysis], AnalysisView]
    confirm_analysis: Callable[[ConfirmAnalysis], AnalysisView]
    reopen_analysis: Callable[[ReopenAnalysis], AnalysisView]
    get_analysis: Callable[[GetAnalysis], AnalysisView]
    add_regression_verification: Callable[
        [AddRegressionVerification], AnalysisView
    ]
    list_analyses: Callable[[ListAnalyses], list[AnalysisSummary]]
    get_defect_report: Callable[[GetDefectReport], DefectReportView]
    assist_analysis: Callable[[AssistAnalysis], AnalysisAssistView]
    export_analysis: Callable[[ExportAnalysis], ExportResultView]
    get_run_report_status: Callable[[GetRunReportStatus], RunReportStatusView]
    get_run_report: Callable[[GetRunReport], RunReportView]
    generate_run_report: Callable[[GenerateRunReport], RunReportView]


def build_analysis_app(
    session_factory: sessionmaker[Session],
    evidence: RunEvidenceReader,
    assistant: AnalysisAssistant | None = None,
    exporter: AnalysisExporter | None = None,
    project_names: ProjectNameReader | None = None,
    run_assistant: RunReportAssistant | None = None,
    version_scopes: VersionScopeReader | None = None,
) -> AnalysisApp:
    def new_uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    def bind(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(), command)

        return bound

    def bind_with_evidence(
        use_case: Callable[
            [AbstractUnitOfWork, RunEvidenceReader, CommandT], ResultT
        ],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            return use_case(new_uow(), evidence, command)

        return bound

    def confirm(command: ConfirmAnalysis) -> AnalysisView:
        return service.confirm_analysis(
            new_uow(), evidence, exporter, project_names, command
        )

    def export(command: ExportAnalysis) -> ExportResultView:
        return service.export_analysis(
            new_uow(), evidence, exporter, project_names, command
        )

    def generate_run_report(command: GenerateRunReport) -> RunReportView:
        return service.generate_run_report(
            new_uow(),
            evidence,
            run_assistant,
            project_names,
            command,
            version_scopes=version_scopes,
        )

    return AnalysisApp(
        create_analysis=bind_with_evidence(service.create_analysis),
        update_analysis=bind(service.update_analysis),
        confirm_analysis=confirm,
        reopen_analysis=bind(service.reopen_analysis),
        get_analysis=bind(service.get_analysis),
        add_regression_verification=bind_with_evidence(
            service.add_regression_verification
        ),
        list_analyses=bind(service.list_analyses),
        get_defect_report=bind(service.get_defect_report),
        assist_analysis=lambda command: service.assist_analysis(
            evidence, assistant, command
        ),
        export_analysis=export,
        get_run_report_status=bind_with_evidence(
            service.get_run_report_status
        ),
        get_run_report=bind_with_evidence(service.get_run_report),
        generate_run_report=generate_run_report,
    )
