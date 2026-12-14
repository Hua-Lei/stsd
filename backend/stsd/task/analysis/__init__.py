"""失败研判子模块。

人工依据模型分析和执行证据，把未通过的修订区分为产品缺陷、用例错误或
环境问题，并保存判定依据；产品缺陷分类下保存缺陷报告。模型辅助只在用户
显式请求时调用，返回建议而不替用户确认分类。研判只引用结果模块已保存的
事实，不重新判断执行结论。
"""

from .app import AnalysisApp, build_analysis_app
from .command import (
    AssistAnalysis,
    ConfirmAnalysis,
    CreateAnalysis,
    GetAnalysis,
    GetDefectReport,
    ListAnalyses,
    ReopenAnalysis,
    UpdateAnalysis,
)
from .domain.errors import (
    AnalysisConfirmed,
    AnalysisError,
    AnalysisNotFound,
    DefectReportIncomplete,
    DuplicateAnalysis,
    InvalidArgument,
    ModelAssistFailed,
    NotADefect,
    ResultNotFound,
    ResultNotTriageable,
)
from .domain.model import (
    AnalysisCategory,
    AnalysisStatus,
    EvidenceRef,
    FailureAnalysis,
)
from .ports import (
    AnalysisAssistRequest,
    AnalysisAssistant,
    AnalysisSuggestion,
    ResultSnapshot,
    RunEvidenceReader,
)
from .service_layer.views import (
    AnalysisAssistView,
    AnalysisSummary,
    AnalysisView,
    DefectReportView,
    EvidenceRefView,
)

__all__ = [
    "AnalysisApp",
    "AnalysisAssistRequest",
    "AnalysisAssistView",
    "AnalysisAssistant",
    "AnalysisCategory",
    "AnalysisConfirmed",
    "AnalysisError",
    "AnalysisNotFound",
    "AnalysisStatus",
    "AnalysisSuggestion",
    "AnalysisSummary",
    "AnalysisView",
    "AssistAnalysis",
    "ConfirmAnalysis",
    "CreateAnalysis",
    "DefectReportIncomplete",
    "DefectReportView",
    "DuplicateAnalysis",
    "EvidenceRef",
    "EvidenceRefView",
    "FailureAnalysis",
    "GetAnalysis",
    "GetDefectReport",
    "InvalidArgument",
    "ListAnalyses",
    "ModelAssistFailed",
    "NotADefect",
    "ReopenAnalysis",
    "ResultNotFound",
    "ResultNotTriageable",
    "ResultSnapshot",
    "RunEvidenceReader",
    "UpdateAnalysis",
    "build_analysis_app",
]
