"""失败研判的用例入口（应用装配）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session, sessionmaker

from .command import (
    AssistAnalysis,
    ConfirmAnalysis,
    CreateAnalysis,
    ExportAnalysis,
    GetAnalysis,
    GetDefectReport,
    ListAnalyses,
    ReopenAnalysis,
    UpdateAnalysis,
)
from .ports import (
    AnalysisAssistant,
    AnalysisExporter,
    ProjectNameReader,
    RunEvidenceReader,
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
    list_analyses: Callable[[ListAnalyses], list[AnalysisSummary]]
    get_defect_report: Callable[[GetDefectReport], DefectReportView]
    assist_analysis: Callable[[AssistAnalysis], AnalysisAssistView]
    export_analysis: Callable[[ExportAnalysis], ExportResultView]


def build_analysis_app(
    session_factory: sessionmaker[Session],
    evidence: RunEvidenceReader,
    assistant: AnalysisAssistant | None = None,
    exporter: AnalysisExporter | None = None,
    project_names: ProjectNameReader | None = None,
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

    return AnalysisApp(
        create_analysis=bind_with_evidence(service.create_analysis),
        update_analysis=bind(service.update_analysis),
        confirm_analysis=confirm,
        reopen_analysis=bind(service.reopen_analysis),
        get_analysis=bind(service.get_analysis),
        list_analyses=bind(service.list_analyses),
        get_defect_report=bind(service.get_defect_report),
        assist_analysis=lambda command: service.assist_analysis(
            evidence, assistant, command
        ),
        export_analysis=export,
    )
