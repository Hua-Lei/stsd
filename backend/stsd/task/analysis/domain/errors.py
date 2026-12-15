"""失败研判子模块的领域错误。"""

from __future__ import annotations


class AnalysisError(Exception):
    """失败研判所有业务错误的基类。"""

    code: str = "ANALYSIS_ERROR"

    def __init__(self, message: str = "") -> None:
        self.message = message or self.code
        super().__init__(self.message)


class InvalidArgument(AnalysisError):
    code = "INVALID_ARGUMENT"


class ResultNotFound(AnalysisError):
    """执行结果不存在，或不属于当前项目。"""

    code = "RESULT_NOT_FOUND"

    def __init__(
        self, run_id: str, testpoint_id: str, revision_ver: int
    ) -> None:
        self.run_id = run_id
        self.testpoint_id = testpoint_id
        self.revision_ver = revision_ver
        super().__init__(
            f"result of revision {revision_ver} of testpoint "
            f"{testpoint_id!r} in run {run_id!r} not found"
        )


class ResultNotTriageable(AnalysisError):
    """只有未通过的结果需要研判。"""

    code = "RESULT_NOT_TRIAGEABLE"

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"result with status {status!r} is not triageable")


class AnalysisNotFound(AnalysisError):
    code = "ANALYSIS_NOT_FOUND"

    def __init__(self, analysis_id: str) -> None:
        self.analysis_id = analysis_id
        super().__init__(f"analysis {analysis_id!r} not found")


class DuplicateAnalysis(AnalysisError):
    """同一条执行结果只能有一条研判记录。"""

    code = "DUPLICATE_ANALYSIS"

    def __init__(self, run_id: str, testpoint_id: str, revision_ver: int) -> None:
        self.run_id = run_id
        self.testpoint_id = testpoint_id
        self.revision_ver = revision_ver
        super().__init__(
            f"revision {revision_ver} of testpoint {testpoint_id!r} "
            f"in run {run_id!r} already has an analysis"
        )


class AnalysisConfirmed(AnalysisError):
    """已确认的研判记录不能直接修改。"""

    code = "ANALYSIS_CONFIRMED"

    def __init__(self, analysis_id: str) -> None:
        self.analysis_id = analysis_id
        super().__init__(
            f"analysis {analysis_id!r} is confirmed; reopen it before editing"
        )


class DefectReportIncomplete(AnalysisError):
    """产品缺陷报告缺少必填内容。"""

    code = "DEFECT_REPORT_INCOMPLETE"

    def __init__(self, message: str) -> None:
        super().__init__(message)


class DuplicateVerification(AnalysisError):
    """同一缺陷研判不能重复绑定同一次回归验证 Run。"""

    code = "DUPLICATE_VERIFICATION"

    def __init__(self, analysis_id: str, run_id: str) -> None:
        self.analysis_id = analysis_id
        self.run_id = run_id
        super().__init__(
            f"run {run_id!r} is already recorded as a verification of "
            f"analysis {analysis_id!r}"
        )


class NotADefect(AnalysisError):
    """只有产品缺陷分类才生成缺陷报告。"""

    code = "NOT_A_DEFECT"

    def __init__(self) -> None:
        super().__init__("analysis is not classified as a product defect")


class ModelAssistFailed(AnalysisError):
    """模型辅助研判没有可用结果或未装配。"""

    code = "MODEL_ASSIST_FAILED"


class ExportFailed(AnalysisError):
    """研判 Markdown 写入失败或导出器未装配。"""

    code = "EXPORT_FAILED"


class RunNotFound(AnalysisError):
    """运行记录不存在，或不属于当前项目。"""

    code = "RUN_NOT_FOUND"

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        super().__init__(f"run {run_id!r} not found")


class RunReportNotFound(AnalysisError):
    """该运行还没有生成 AI 分析报告。"""

    code = "RUN_REPORT_NOT_FOUND"

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        super().__init__(f"analysis report for run {run_id!r} not found")


class TriageIncomplete(AnalysisError):
    """仍有需要研判的执行结果没有确认。"""

    code = "TRIAGE_INCOMPLETE"

    def __init__(self, message: str) -> None:
        super().__init__(message)
