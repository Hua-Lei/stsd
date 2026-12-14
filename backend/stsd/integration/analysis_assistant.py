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
)
from stsd.task.results import (
    GetRevisionTraces,
    ResultError,
    ResultsApp,
)

_SYSTEM_PROMPT = """你是 Web API 测试失败研判助手。根据给定的执行证据判断失败原因。
分类只能是：
- product_defect：被测产品本身的行为不符合预期
- case_error：测试用例或测试实现写错了
- environment_issue：测试环境、网络、依赖或数据准备问题
只有证据支持时才选择分类；无法判断时 category 为 null。
只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外说明。字段：
category：上述三个值之一或 null
basis：判定依据，引用具体的检查项、输出或 HTTP 响应
model_analysis：对失败原因的分析
expected：预期结果
actual：实际结果
repro_steps：重现步骤
environment：环境说明
没有把握的字段输出空字符串。"""

_CATEGORY_ALIASES = {
    "product_defect": "product_defect",
    "产品缺陷": "product_defect",
    "case_error": "case_error",
    "用例错误": "case_error",
    "environment_issue": "environment_issue",
    "环境问题": "environment_issue",
}

_OUTPUT_LIMIT = 6000
_DESCRIPTION_LIMIT = 4000
_MESSAGE_LIMIT = 1000
_BODY_LIMIT = 2000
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
        evidence = {
            "task_name": result.task_name,
            "project_version": result.project_version,
            "target_base_url": result.target_base_url,
            "testpoint_name": result.testpoint_name,
            "testpoint_description": _head(
                self._description(result.testpoint_id, result.revision_ver),
                _DESCRIPTION_LIMIT,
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
            request,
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

    def _description(self, testpoint_id: str, revision_ver: int) -> str:
        try:
            detail = self._library.get_testpoint_detail(
                GetTestPointDetail(
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                )
            )
        except LibraryError:
            return ""
        return detail.description if detail is not None else ""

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
        request: AnalysisAssistRequest,
        messages: tuple[LLMMessage, ...],
    ) -> str:
        completed: LLMCompleted | None = None
        parts: list[str] = []
        for event in self._llm.stream(
            LLMRequest(
                messages=messages,
                tools=(),
                project_id=request.project_id,
                actor_id=request.actor_id,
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
