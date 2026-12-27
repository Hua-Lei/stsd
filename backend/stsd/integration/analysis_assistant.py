"""用 Agent 的模型端口执行一次失败研判建议。

这里只组装证据、发一次无工具调用和解析结果；分析结论不落库，最终分类仍由
人确认。模型或连接未配置时由 ``LLMClient`` 抛出的错误原样向上传递。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from stsd.agent.ports import (
    LLMClient,
    LLMCompleted,
    LLMMessage,
    LLMRequest,
    LLMTextDelta,
)
from stsd.library import GetTestPointDetail, LibraryApp, LibraryError
from stsd.task.analysis import (
    AnalysisAssistRequest,
    AnalysisAssistant,
    AnalysisSuggestion,
    ModelAssistFailed,
    ResultSnapshot,
    RunReportRequest,
)
from stsd.task.results import (
    GetRevisionTraces,
    ResultError,
    ResultsApp,
)

_SYSTEM_PROMPT = """你是 Web API 测试失败研判助手。根据给定的执行证据判断失败原因，输出要便于工程师在 10 秒内看懂。
分类只能是：
- product_defect：被测产品本身的行为不符合预期
- case_error：测试用例或测试实现写错了
- environment_issue：测试环境、网络、依赖或数据准备问题
只有证据支持时才选择分类；无法判断时 category 为 null。
只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外说明。字段：
category：上述三个值之一或 null
basis：1~2 句精炼判定依据，直接引用最核心的检查项、状态码或指标数值
model_analysis：用简洁 Markdown 分层输出，禁止写成一整段密不透风的纯文本，结构固定为：
  **结论**：一句话说明挂在哪里、为什么归为此类
  **关键证据**：2~3 条短要点，加粗核心指标/状态码/报错
  **根因与建议**：1~2 条最可能的根因及排查方向
expected：一句话描述预期行为或阈值
actual：一句话描述实际观察到的核心偏差
repro_steps：按 1. / 2. / 3. 分行编号，每步一行
environment：简洁列出目标地址、环境与关键负载参数
没有把握的字段输出空字符串。"""

_CATEGORY_ALIASES = {
    "product_defect": "product_defect",
    "产品缺陷": "product_defect",
    "case_error": "case_error",
    "用例错误": "case_error",
    "environment_issue": "environment_issue",
    "环境问题": "environment_issue",
}

_SYSTEM_REPORT_PROMPT = """你是 Web API 测试报告撰写助手。根据给定的运行信息、全部执行结果和已确认的人工研判，生成一份高可读性、结论先行的中文 Markdown 运行分析报告。
写作原则：
- **结论先行、拒绝流水账**：让研发/测试负责人在 30 秒内看清「能不能放行、挂了哪几条、先修什么」。
- **避免重复啰嗦**：同一条失败用例只讲一次核心现象与根因，不要把同一段话在「判定依据」和「缺陷报告」里重复写两遍。
- **减少噪音**：正文中用用例名和任务名，不要反复粘贴 32 位内部 UUID（如 project_id、analysis_id）或内部字段名（如 results[].status）；必要标识仅放在文末基础信息表。
- **严格忠于事实**：只依据给定材料，不得编造未出现的数据；若提供了本轮测试范围、排除项与需求覆盖统计，必须准确保留原始确定性计数。

建议结构：
1. **# 标题** + **> 一句话执行结论**（通过率、是否阻塞发布、最核心的 1~3 个风险）
2. **## 1. 未通过用例速览与优先级**（紧凑表格：用例 | 归类 | 核心现象与关键指标 | 建议动作；紧跟 P0/P1/P2 修复建议清单）
3. **## 2. 失败用例精炼分析**（按严重度排序，每条只保留：核心现象、根因判断、最小复现要点，使用短要点加粗关键数字）
4. **## 3. 通过项与测试范围概要**（简明表格汇总通过用例；若材料含范围/排除项/需求覆盖率，简洁列出）
5. **## 4. 运行基础信息**（紧凑表格列出任务、版本、环境、目标地址、执行时间及问题归类计数）

只输出 Markdown 正文，不要用代码围栏包裹整份报告。"""

_OUTPUT_LIMIT = 6000
_DESCRIPTION_LIMIT = 4000
_MESSAGE_LIMIT = 1000
_BODY_LIMIT = 2000
_REPORT_OUTPUT_LIMIT = 1500
_REPORT_EVIDENCE_LIMIT = 800
_MAX_CHECKS = 20
_MAX_TRACES = 5


class LLMAnalysisAssistant(AnalysisAssistant):
    def __init__(
        self,
        llm: LLMClient,
        results: ResultsApp,
        library: LibraryApp,
    ) -> None:
        self._llm = llm
        self._results = results
        self._library = library

    def suggest(
        self, request: AnalysisAssistRequest
    ) -> AnalysisSuggestion:
        result = request.result
        revision_detail = self._revision_detail(
            result.testpoint_id, result.revision_ver
        )
        evidence = {
            "task_name": result.task_name,
            "project_version": result.project_version,
            "target_base_url": result.target_base_url,
            "testpoint_name": result.testpoint_name,
            "testpoint_description": _head(
                revision_detail.description if revision_detail else "",
                _DESCRIPTION_LIMIT,
            ),
            "testpoint_requirements": (
                [ref.to_dict() for ref in revision_detail.requirements]
                if revision_detail
                else []
            ),
            "testpoint_spec": (
                revision_detail.spec.to_dict()
                if revision_detail and revision_detail.spec is not None
                else None
            ),
            "result_status": result.status,
            "output": _limit(result.output, _OUTPUT_LIMIT),
            "checks": [
                {
                    "name": check.name,
                    "status": check.status,
                    "message": _limit(check.message, _MESSAGE_LIMIT),
                }
                for check in result.checks[:_MAX_CHECKS]
            ],
            "http_traces": self._traces(result),
        }
        text = self._complete(
            request.project_id,
            request.actor_id,
            (
                LLMMessage(role="system", content=_SYSTEM_PROMPT),
                LLMMessage(
                    role="user",
                    content=(
                        "以下是一次执行的结果证据（JSON）：\n"
                        + json.dumps(evidence, ensure_ascii=False)
                        + "\n请按系统要求输出 JSON。"
                    ),
                ),
            ),
        )
        if not text.strip():
            raise ModelAssistFailed("model returned an empty analysis")
        return _parse(text)

    def generate(self, request: RunReportRequest) -> str:
        payload = self._report_payload(request)
        text = self._complete(
            request.project_id,
            request.actor_id,
            (
                LLMMessage(role="system", content=_SYSTEM_REPORT_PROMPT),
                LLMMessage(
                    role="user",
                    content=(
                        "以下是本次运行的全部结果与已确认研判（JSON）：\n"
                        + json.dumps(payload, ensure_ascii=False)
                        + "\n请按系统要求生成 Markdown 分析报告。"
                    ),
                ),
            ),
        )
        body = text.strip()
        if body.startswith("```"):
            body = re.sub(r"^```(?:markdown|md)?\s*", "", body)
            body = re.sub(r"\s*```$", "", body)
        body = body.strip()
        if not body:
            raise ModelAssistFailed("model returned an empty run report")
        return body

    def _report_payload(self, request: RunReportRequest) -> dict[str, Any]:
        analyses = {
            (view.testpoint_id, view.revision_ver): view
            for view in request.analyses
        }
        counts: dict[str, int] = {
            "total": len(request.results),
            "passed": 0,
            "failed": 0,
            "error": 0,
            "not_run": 0,
        }
        results: list[dict[str, Any]] = []
        for item in request.results:
            status = item.status if item.status in counts else "other"
            counts[status] = counts.get(status, 0) + 1
            row: dict[str, Any] = {
                "testpoint_id": item.testpoint_id,
                "revision_ver": item.revision_ver,
                "testpoint_name": item.testpoint_name,
                "status": item.status,
                "duration_ms": item.duration_ms,
                "trace_count": item.trace_count,
                "output_excerpt": _limit(
                    item.output, _REPORT_OUTPUT_LIMIT
                ),
                "checks": [
                    {
                        "name": check.name,
                        "status": check.status,
                        "message": _limit(
                            check.message, _MESSAGE_LIMIT
                        ),
                    }
                    for check in item.checks[:_MAX_CHECKS]
                ],
            }
            analysis = analyses.get(
                (item.testpoint_id, item.revision_ver)
            )
            if analysis is not None:
                row["analysis"] = self._analysis_payload(analysis)
            results.append(row)
        payload: dict[str, Any] = {
            "project_id": request.project_id,
            "project_name": request.project_name,
            "task_id": request.task_id,
            "task_name": request.task_name,
            "project_version": request.project_version,
            "env_name": request.env_name,
            "target_version": request.target_version,
            "target_base_url": request.target_base_url,
            "received_at": request.received_at,
            "run_id": request.run_id,
            "counts": counts,
            "results": results,
        }
        scope = request.version_scope
        if scope is not None:
            total_req = scope.total_requirements
            payload["version_scope"] = {
                "summary": scope.summary,
                "in_scope": [
                    {
                        "kind": item.kind,
                        "ref": item.ref,
                        "title": item.title,
                        "note": item.note,
                    }
                    for item in scope.in_scope
                ],
                "exclusions": [
                    {
                        "target": excl.target,
                        "reason": excl.reason,
                    }
                    for excl in scope.exclusions
                ],
                "requirement_coverage": {
                    "covered_count": scope.covered_count,
                    "total_requirements": total_req,
                    "coverage_rate": (
                        round(scope.covered_count / total_req, 4)
                        if total_req > 0
                        else None
                    ),
                    "uncovered_req_ids": list(scope.uncovered_req_ids),
                    "frozen_testpoint_count": scope.frozen_testpoint_count,
                },
            }
        return payload

    def _analysis_payload(self, view: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "analysis_id": view.analysis_id,
            "category": view.category,
            "basis": view.basis,
            "model_analysis": _limit(
                view.model_analysis, _DESCRIPTION_LIMIT
            ),
            "confirmed_by": view.confirmed_by,
            "confirmed_at": view.confirmed_at,
            "evidence": [
                {
                    "kind": ref.kind,
                    "label": ref.label,
                    "check_name": ref.check_name,
                    "trace_index": ref.trace_index,
                    "note": ref.note,
                    "excerpt": _limit(
                        ref.excerpt, _REPORT_EVIDENCE_LIMIT
                    ),
                }
                for ref in view.evidence
            ],
        }
        defect = view.defect
        if defect is not None:
            payload["defect_report"] = {
                "expected": defect.expected,
                "actual": defect.actual,
                "repro_steps": defect.repro_steps,
                "environment": defect.environment,
                "version": defect.version,
            }
        return payload

    def _revision_detail(
        self, testpoint_id: str, revision_ver: int
    ) -> Any | None:
        try:
            return self._library.get_testpoint_detail(
                GetTestPointDetail(
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                )
            )
        except LibraryError:
            return None

    def _traces(self, result: ResultSnapshot) -> list[dict[str, Any]]:
        if not result.trace_count:
            return []
        try:
            traces = self._results.get_revision_traces(
                GetRevisionTraces(
                    run_id=result.run_id,
                    testpoint_id=result.testpoint_id,
                    revision_ver=result.revision_ver,
                )
            )
        except ResultError:
            return []
        return [
            {
                "check_name": trace.check_name,
                "method": trace.method,
                "url": trace.url,
                "status_code": trace.status_code,
                "error": trace.error,
                "request_body": _limit(trace.request_body, _BODY_LIMIT),
                "response_body": _limit(trace.response_body, _BODY_LIMIT),
            }
            for trace in traces[:_MAX_TRACES]
        ]

    def _complete(
        self,
        project_id: str,
        actor_id: str,
        messages: tuple[LLMMessage, ...],
    ) -> str:
        completed: LLMCompleted | None = None
        parts: list[str] = []
        for event in self._llm.stream(
            LLMRequest(
                messages=messages,
                tools=(),
                project_id=project_id,
                actor_id=actor_id,
            )
        ):
            if isinstance(event, LLMTextDelta):
                parts.append(event.delta)
            elif isinstance(event, LLMCompleted):
                completed = event
        if completed is None:
            raise ModelAssistFailed(
                "model stream ended without a completion event"
            )
        return completed.text or "".join(parts)


def _parse(text: str) -> AnalysisSuggestion:
    data = _json_object(text)
    if data is None:
        return AnalysisSuggestion(
            category=None,
            basis="",
            model_analysis=text.strip(),
        )
    return AnalysisSuggestion(
        category=_category(data.get("category")),
        basis=_text(data.get("basis")),
        model_analysis=_text(data.get("model_analysis")) or text.strip(),
        expected=_text(data.get("expected")),
        actual=_text(data.get("actual")),
        repro_steps=_text(data.get("repro_steps")),
        environment=_text(data.get("environment")),
    )


def _json_object(text: str) -> Mapping[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(cleaned[start : end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _category(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return _CATEGORY_ALIASES.get(text.lower()) or _CATEGORY_ALIASES.get(text)


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _limit(value: str, limit: int) -> str:
    return value[-limit:] if len(value) > limit else value


def _head(value: str, limit: int) -> str:
    return value[:limit] if len(value) > limit else value
