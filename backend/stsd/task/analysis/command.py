"""失败研判的命令与读请求对象。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .domain.model import EvidenceRef


@dataclass(frozen=True)
class CreateAnalysis:
    project_id: str
    actor_id: str
    run_id: str
    testpoint_id: str
    revision_ver: int
    category: str | None = None
    basis: str = ""
    suggested_category: str | None = None
    model_analysis: str = ""
    evidence: Sequence[EvidenceRef] = ()
    expected: str = ""
    actual: str = ""
    repro_steps: str = ""
    environment: str = ""


@dataclass(frozen=True)
class UpdateAnalysis:
    """整包替换一条草稿研判的内容；身份字段不可改。"""

    project_id: str
    actor_id: str
    analysis_id: str
    category: str | None = None
    basis: str = ""
    suggested_category: str | None = None
    model_analysis: str = ""
    evidence: Sequence[EvidenceRef] = ()
    expected: str = ""
    actual: str = ""
    repro_steps: str = ""
    environment: str = ""


@dataclass(frozen=True)
class ConfirmAnalysis:
    project_id: str
    actor_id: str
    analysis_id: str


@dataclass(frozen=True)
class ReopenAnalysis:
    project_id: str
    actor_id: str
    analysis_id: str


@dataclass(frozen=True)
class AddRegressionVerification:
    '''把一次回归执行登记为已确认产品缺陷的回归验证记录。'''

    project_id: str
    actor_id: str
    analysis_id: str
    run_id: str
    note: str = ""


@dataclass(frozen=True)
class GetAnalysis:
    project_id: str
    analysis_id: str


@dataclass(frozen=True)
class ListAnalyses:
    project_id: str
    run_id: str | None = None
    task_id: str | None = None
    category: str | None = None
    status: str | None = None
    limit: int = 50


@dataclass(frozen=True)
class GetDefectReport:
    project_id: str
    analysis_id: str


@dataclass(frozen=True)
class AssistAnalysis:
    """对一条未通过结果调用一次模型辅助研判；不保存记录。"""

    project_id: str
    actor_id: str
    run_id: str
    testpoint_id: str
    revision_ver: int


@dataclass(frozen=True)
class ExportAnalysis:
    """把一条研判记录导出为 Markdown 文件。"""

    project_id: str
    actor_id: str
    analysis_id: str


@dataclass(frozen=True)
class GetRunReportStatus:
    project_id: str
    run_id: str


@dataclass(frozen=True)
class GetRunReport:
    project_id: str
    run_id: str


@dataclass(frozen=True)
class GenerateRunReport:
    project_id: str
    actor_id: str
    run_id: str
