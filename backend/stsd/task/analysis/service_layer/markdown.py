"""把一条研判记录渲染成 Markdown 文件。

渲染只读取研判读模型、结果快照和 HTTP 现场；证据只包含研判时选中的条目，
不复制整次运行的其他结果。
"""

from __future__ import annotations

import json
import re
from datetime import datetime

from stsd.shared.execution import HttpTrace

from ...common import to_iso
from ..ports import ResultSnapshot, VersionScopeSnapshot
from .views import AnalysisView, EvidenceRefView

_CATEGORY_LABELS = {
    "product_defect": "产品缺陷",
    "case_error": "用例错误",
    "environment_issue": "环境问题",
}

_MODE_LABELS = {
    "auto": "自动（确认时）",
    "manual": "手动导出",
}


def render(
    view: AnalysisView,
    snapshot: ResultSnapshot | None,
    traces: tuple[HttpTrace, ...],
    *,
    project_name: str = "",
    exported_at: datetime,
    mode: str = "manual",
) -> str:
    blocks = [
        _front_matter(view, exported_at),
        f"# 失败研判：{view.testpoint_name or view.testpoint_id}",
        _banner(view),
        "## 概览\n\n" + _overview(view, snapshot, project_name),
        _conclusion(view),
    ]
    if view.model_analysis.strip():
        blocks.append(
            "## 模型辅助分析\n\n"
            "> 以下内容由模型生成，仅供参考；最终分类以人工确认为准。\n\n"
            f"{view.model_analysis.strip()}"
        )
    if view.category == "product_defect":
        blocks.append(_defect_report(view))
    if view.category == "product_defect" and view.verifications:
        blocks.append(_verifications(view))
    blocks.append(_evidence(view, snapshot, traces))
    blocks.append(_export_info(view, exported_at, mode))
    return "\n\n".join(blocks).rstrip() + "\n"


def file_name(view: AnalysisView) -> str:
    parts = [
        view.project_version or "unknown-version",
        view.task_name or view.task_id,
        view.testpoint_name or view.testpoint_id,
        f"r{view.revision_ver}",
        view.category or "unclassified",
    ]
    prefix = "-".join(
        part for part in (_safe_part(value) for value in parts) if part
    )
    suffix = _safe_part(view.analysis_id[-8:])
    max_prefix = max(0, 180 - len(suffix) - len(".md") - 1)
    if len(prefix) > max_prefix:
        prefix = prefix[:max_prefix].rstrip("-._")
    name = f"{prefix}-{suffix}" if prefix else f"triage-{suffix}"
    return f"{name}.md"


def report_file_name(
    task_name: str, project_version: str, run_id: str
) -> str:
    parts = [
        _safe_part(project_version or "unknown-version"),
        _safe_part(task_name or "task"),
        _safe_part(f"run-{run_id[-8:]}"),
        "ai-analysis-report",
    ]
    prefix = "-".join(part for part in parts if part)
    max_prefix = 180 - len(".md")
    if len(prefix) > max_prefix:
        prefix = prefix[:max_prefix].rstrip("-._")
    return f"{prefix or 'ai-analysis-report'}.md"


def with_stale_notice(
    content: str, *, generated_at: str, generated_by: str
) -> str:
    notice = (
        "> **标注：报告基于旧研判**\n"
        f"> 本报告生成于 {generated_at or '—'}"
        f"（{generated_by or '—'}）。生成后相关研判已被撤回或修改，"
        "以下内容可能已过期，仅供历史参考。"
    )
    return f"{notice}\n\n{content}"


def _front_matter(view: AnalysisView, exported_at: datetime) -> str:
    fields: tuple[tuple[str, object], ...] = (
        ("document", "failure-triage"),
        ("schema", 1),
        ("analysis_id", view.analysis_id),
        ("status", view.status),
        ("category", view.category),
        ("project_id", view.project_id),
        ("project_version", view.project_version),
        ("task_id", view.task_id),
        ("run_id", view.run_id),
        ("testpoint_id", view.testpoint_id),
        ("revision_ver", view.revision_ver),
        ("result_status", view.result_status),
        ("confirmed_by", view.confirmed_by),
        ("confirmed_at", view.confirmed_at),
        ("exported_at", to_iso(exported_at)),
    )
    lines = ["---"]
    lines.extend(f"{key}: {_yaml(value)}" for key, value in fields)
    lines.append("---")
    return "\n".join(lines)


def _banner(view: AnalysisView) -> str:
    status = "已确认" if view.status == "confirmed" else "草稿"
    category = _category_label(view.category)
    version = view.project_version or "—"
    return (
        f"> {status} · {category} · 项目版本 {version} · "
        f"执行结果 {view.result_status or '—'}"
    )


def _overview(
    view: AnalysisView,
    snapshot: ResultSnapshot | None,
    project_name: str,
) -> str:
    project = (
        f"{project_name}（`{view.project_id}`）"
        if project_name
        else f"`{view.project_id}`"
    )
    task = f"{view.task_name or view.task_id}（`{view.task_id}`）"
    testpoint = (
        f"{view.testpoint_name or view.testpoint_id}"
        f"（`{view.testpoint_id}` · r{view.revision_ver}）"
    )
    duration = (
        f"{snapshot.duration_ms:.1f} ms" if snapshot is not None else "—"
    )
    rows = [
        ("项目", project),
        ("任务", task),
        ("运行", f"`{view.run_id}`"),
        (
            "执行时间",
            snapshot.received_at if snapshot and snapshot.received_at else "—",
        ),
        ("测试点", testpoint),
        ("项目版本", view.project_version or "—"),
        (
            "目标版本",
            snapshot.target_version
            if snapshot and snapshot.target_version
            else "—",
        ),
        ("执行目标", view.target_base_url or "—"),
        ("执行结果", view.result_status or "—"),
        ("执行耗时", duration),
        (
            "研判状态",
            "已确认" if view.status == "confirmed" else "草稿",
        ),
        ("研判人", view.confirmed_by or "—"),
        ("确认时间", view.confirmed_at or "—"),
    ]
    lines = ["| 项目 | 内容 |", "| --- | --- |"]
    lines.extend(f"| {key} | {_cell(value)} |" for key, value in rows)
    return "\n".join(lines)


def _conclusion(view: AnalysisView) -> str:
    basis = view.basis.strip() or "（未填写）"
    lines = [
        "## 研判结论",
        "",
        f"- **分类**：{_category_label(view.category)}",
        "- **判定依据**：",
        "",
        f"  {_block(basis, '  ')}",
    ]
    if view.suggested_category:
        lines.append(
            f"- **模型建议**：{_category_label(view.suggested_category)}"
        )
    lines.append(
        f"- **最近更新**：{view.updated_by} · {view.updated_at or '—'}"
    )
    return "\n".join(lines)


def _defect_report(view: AnalysisView) -> str:
    defect = view.defect
    expected = defect.expected if defect else ""
    actual = defect.actual if defect else ""
    repro_steps = defect.repro_steps if defect else ""
    environment = defect.environment if defect else ""
    lines = [
        "## 缺陷报告",
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
        f"| 版本 | {_cell(view.project_version or '—')} |",
        f"| 环境 | {_cell(environment or '—')} |",
        "",
        "### 预期结果",
        "",
        expected.strip() or "（未填写）",
        "",
        "### 实际结果",
        "",
        actual.strip() or "（未填写）",
        "",
        "### 重现步骤",
        "",
        repro_steps.strip() or "（未填写）",
        "",
        "### 证据",
        "",
        _evidence_summary(view.evidence),
        "",
        "完整执行证据见下一节。",
    ]
    return "\n".join(lines)


_CONCLUSION_LABELS = {
    "fixed": "已修复（复测通过）",
    "still_failing": "仍失败（复测未通过）",
    "inconclusive": "无法判定（复测未运行）",
}


def _verifications(view: AnalysisView) -> str:
    lines = [
        "## 回归验证记录",
        "",
        "| 验证 Run | 项目版本 | 环境 | 目标版本 | 目标地址 | 复测修订 "
        "| 复测结果 | 结论 | 备注 | 验证人 | 验证时间 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in view.verifications:
        if item.verify_revision_ver != view.revision_ver:
            revision = (
                f"r{view.revision_ver} → r{item.verify_revision_ver}"
                "（用例已重审变更）"
            )
        else:
            revision = f"r{item.verify_revision_ver}"
        values = (
            f"`{item.verify_run_id}`",
            item.verify_project_version or "—",
            item.verify_env_name or "—",
            item.verify_target_version or "—",
            item.verify_target_base_url or "—",
            revision,
            item.verify_result_status or "—",
            _CONCLUSION_LABELS.get(item.conclusion, item.conclusion),
            item.note or "—",
            item.verified_by or "—",
            item.verified_at or "—",
        )
        lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
    return "\n".join(lines)


def _evidence(
    view: AnalysisView,
    snapshot: ResultSnapshot | None,
    traces: tuple[HttpTrace, ...],
) -> str:
    if not view.evidence:
        return "## 执行证据\n\n未选择证据。"
    lines = ["## 执行证据"]
    checks = [ref for ref in view.evidence if ref.kind == "check"]
    if checks:
        lines.extend(["", "### 子检查项"])
        for ref in checks:
            lines.extend(_check_block(ref, snapshot))
    http_traces = [
        ref for ref in view.evidence if ref.kind == "http_trace"
    ]
    if http_traces:
        lines.extend(["", "### HTTP 现场"])
        for ref in http_traces:
            lines.extend(_trace_block(ref, traces))
    outputs = [ref for ref in view.evidence if ref.kind == "output"]
    if outputs:
        lines.extend(["", "### 原始输出节选"])
        for ref in outputs:
            lines.extend(
                [
                    "",
                    _fence(ref.excerpt.strip() or "（空）"),
                ]
            )
    manuals = [ref for ref in view.evidence if ref.kind == "manual"]
    if manuals:
        lines.extend(["", "### 人工补充"])
        for ref in manuals:
            lines.append(
                f"- {ref.note.strip() or ref.excerpt.strip() or '（空）'}"
            )
    return "\n".join(lines)


def _check_block(
    ref: EvidenceRefView, snapshot: ResultSnapshot | None
) -> list[str]:
    name = ref.check_name or ref.label or "检查项"
    check = None
    for candidate in (snapshot.checks if snapshot else ()):
        if candidate.name in {ref.check_name, ref.label, name}:
            check = candidate
            break
    status = check.status if check is not None else "unknown"
    duration = (
        f"{check.duration_ms:.1f} ms" if check is not None else "—"
    )
    message = ref.excerpt.strip()
    if not message and check is not None:
        message = check.message.strip()
    lines = [
        "",
        f"#### `{name}` · {status}",
        "",
        f"- 耗时：{duration}",
        f"- 说明：{ref.note.strip() or '—'}",
        "",
        _fence(message or "（空）"),
    ]
    return lines


def _trace_block(
    ref: EvidenceRefView, traces: tuple[HttpTrace, ...]
) -> list[str]:
    index = ref.trace_index
    trace = traces[index] if index is not None and 0 <= index < len(traces) else None
    if trace is None:
        label = ref.label or (
            f"HTTP #{index + 1}" if index is not None else "HTTP 现场"
        )
        return [
            "",
            f"#### {label}",
            "",
            "- 证据正文不可用",
            "",
            _fence(ref.excerpt.strip() or "（空）"),
        ]
    number = index + 1 if index is not None else "?"
    status = trace.status_code if trace.status_code is not None else "ERR"
    lines = [
        "",
        f"#### {number}. {trace.method} {trace.url} · {status}",
        "",
        f"- 归属检查项：{trace.check_name or '模块级'}",
        f"- 耗时：{trace.duration_ms:.1f} ms",
        f"- 错误：{trace.error or '—'}",
        "",
        "请求体：",
        "",
        _fence(trace.request_body.strip() or "（空）"),
        "",
        "响应体：",
        "",
        _fence(trace.response_body.strip() or "（空）"),
    ]
    return lines


def _evidence_summary(evidence: tuple[EvidenceRefView, ...]) -> str:
    if not evidence:
        return "未选择证据"
    lines: list[str] = []
    for ref in evidence:
        if ref.kind == "check":
            lines.append(f"- 子检查项 `{ref.check_name or ref.label}`")
        elif ref.kind == "http_trace":
            label = ref.label or (
                f"HTTP #{ref.trace_index + 1}"
                if ref.trace_index is not None
                else "HTTP 现场"
            )
            lines.append(f"- HTTP 现场：{label}")
        elif ref.kind == "output":
            lines.append(f"- 原始输出节选（{len(ref.excerpt)} 字符）")
        elif ref.kind == "manual":
            lines.append(
                f"- 人工补充：{ref.note.strip() or ref.excerpt.strip()}"
            )
    return "\n".join(lines) if lines else "未选择证据"


def _export_info(
    view: AnalysisView, exported_at: datetime, mode: str
) -> str:
    lines = [
        "## 导出信息",
        "",
        f"- 研判编号：`{view.analysis_id}`",
        f"- 任务：`{view.task_id}`",
        f"- 运行：`{view.run_id}`",
        f"- 测试点修订：`{view.testpoint_id}` r{view.revision_ver}",
        f"- 导出时间：{to_iso(exported_at)}",
        f"- 导出方式：{_MODE_LABELS.get(mode, mode)}",
    ]
    return "\n".join(lines)


def _category_label(value: str | None) -> str:
    if not value:
        return "未分类"
    return _CATEGORY_LABELS.get(value, value)


def _yaml(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def _cell(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", " <br> ")


def _block(value: str, indent: str) -> str:
    return value.replace("\n", f"\n{indent}")


def _fence(value: str) -> str:
    text = value.strip()
    if not text:
        return "```text\n（空）\n```"
    lang = "json" if _looks_like_json(text) else "text"
    return f"```{lang}\n{text}\n```"


def _looks_like_json(value: str) -> bool:
    if not value.startswith(("{", "[")):
        return False
    try:
        json.loads(value)
    except ValueError:
        return False
    return True


def render_scope_appendix(scope: VersionScopeSnapshot | None) -> str:
    if scope is None or (
        not scope.summary and not scope.in_scope and not scope.exclusions
    ):
        return ""
    lines = ["## 附：本轮范围、排除项与需求覆盖统计（确定性统计）"]
    if scope.summary.strip():
        lines.extend(["", "### 本轮范围概述", "", scope.summary.strip()])
    if scope.in_scope:
        lines.extend(["", "### 纳入范围", ""])
        for item in scope.in_scope:
            title = f"（{item.title}）" if item.title else ""
            note = f" — {item.note}" if item.note else ""
            lines.append(f"- [{item.kind}] `{item.ref}`{title}{note}")
    lines.extend(["", "### 排除项与排除原因", ""])
    if scope.exclusions:
        for excl in scope.exclusions:
            reason = excl.reason.strip() or "未说明原因"
            lines.append(f"- `{excl.target}`：{reason}")
    else:
        lines.append("- （无排除项）")
    if scope.total_requirements > 0:
        pct = scope.covered_count / scope.total_requirements * 100
        ratio_text = (
            f"{scope.covered_count} / {scope.total_requirements}（{pct:.1f}%）"
        )
    else:
        ratio_text = "0 / 0（N/A）"
    uncovered = (
        "、".join(f"`{req}`" for req in scope.uncovered_req_ids)
        if scope.uncovered_req_ids
        else "无"
    )
    lines.extend(
        [
            "",
            "### 需求覆盖统计（按已冻结修订计算）",
            "",
            f"- 需求覆盖（分子/分母）：{ratio_text}",
            f"- 已冻结有效用例数：{scope.frozen_testpoint_count}",
            f"- 未覆盖需求：{uncovered}",
        ]
    )
    return "\n".join(lines)


def _safe_part(value: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", value).strip("._-")
    return cleaned or "unknown"
