"""失败研判所需的只读端口与模型辅助端口。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from stsd.shared.execution import CheckResult, HttpTrace

if TYPE_CHECKING:
    from .service_layer.views import AnalysisView


@dataclass(frozen=True)
class ResultSnapshot:
    """一条执行结果在研判时需要的展示与证据字段。"""

    run_id: str
    task_id: str
    task_name: str
    project_version: str
    target_base_url: str
    testpoint_id: str
    revision_ver: int
    testpoint_name: str
    status: str
    output: str = ""
    checks: tuple[CheckResult, ...] = ()
    trace_count: int = 0
    duration_ms: float = 0.0
    received_at: str | None = None
    env_name: str = ""
    target_version: str = ""


class RunEvidenceReader(Protocol):
    """从结果系统读取执行结果；只返回属于指定项目的结果。"""

    def get_result(
        self,
        project_id: str,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
    ) -> ResultSnapshot | None: ...

    def get_results(
        self, project_id: str, run_id: str
    ) -> tuple[ResultSnapshot, ...] | None: ...

    def get_traces(
        self,
        project_id: str,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
    ) -> tuple[HttpTrace, ...]: ...


@dataclass(frozen=True)
class ExportedFile:
    file_name: str
    file_path: str
    saved_at: datetime


class AnalysisExporter(Protocol):
    def save(
        self, project_id: str, file_name: str, content: str
    ) -> ExportedFile: ...


class ProjectNameReader(Protocol):
    def get_name(self, project_id: str) -> str | None: ...


@dataclass(frozen=True)
class AnalysisAssistRequest:
    """一次模型辅助研判的输入；结果快照已经过项目归属校验。"""

    project_id: str
    actor_id: str
    result: ResultSnapshot


@dataclass(frozen=True)
class AnalysisSuggestion:
    """模型给出的研判建议；最终分类仍由人确认。"""

    category: str | None
    basis: str
    model_analysis: str
    expected: str = ""
    actual: str = ""
    repro_steps: str = ""
    environment: str = ""


class AnalysisAssistant(Protocol):
    def suggest(self, request: AnalysisAssistRequest) -> AnalysisSuggestion:
        """根据结果证据给出一次建议；模型错误向上抛出。"""
        ...


@dataclass(frozen=True)
class ScopeEntrySnapshot:
    """一条纳入范围的条目快照。"""

    kind: str
    ref: str
    title: str = ""
    note: str = ""


@dataclass(frozen=True)
class ExclusionEntrySnapshot:
    """一条排除项快照。"""

    target: str
    reason: str = ""


@dataclass(frozen=True)
class VersionScopeSnapshot:
    """某个项目版本的测试范围、排除项与需求覆盖统计快照。"""

    summary: str = ""
    in_scope: tuple[ScopeEntrySnapshot, ...] = ()
    exclusions: tuple[ExclusionEntrySnapshot, ...] = ()
    covered_count: int = 0
    total_requirements: int = 0
    uncovered_req_ids: tuple[str, ...] = ()
    frozen_testpoint_count: int = 0


class VersionScopeReader(Protocol):
    def get_scope(
        self, project_id: str, proj_ver: str
    ) -> VersionScopeSnapshot | None: ...


@dataclass(frozen=True)
class RunReportRequest:
    """生成一次运行级 AI 分析报告所需的全部已确认材料。"""

    project_id: str
    actor_id: str
    run_id: str
    task_id: str
    task_name: str
    project_version: str
    target_base_url: str
    received_at: str | None
    project_name: str
    results: tuple[ResultSnapshot, ...]
    analyses: tuple[AnalysisView, ...]
    env_name: str = ""
    target_version: str = ""
    version_scope: VersionScopeSnapshot | None = None


class RunReportAssistant(Protocol):
    def generate(self, request: RunReportRequest) -> str:
        """返回 Markdown 报告正文；模型错误向上抛出。"""
        ...
