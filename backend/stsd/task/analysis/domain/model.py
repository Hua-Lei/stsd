"""失败研判记录。

研判是人工对一次执行结果的归因：把未通过的修订区分为产品缺陷、用例错误
或环境问题，并记录判定依据。产品缺陷分类下同时保存缺陷报告内容。研判不
重新判断执行结论，只引用结果模块已保存的事实。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from ...common import utc_now
from .errors import (
    AnalysisConfirmed,
    DefectReportIncomplete,
    InvalidArgument,
)

EVIDENCE_KINDS = frozenset({"check", "http_trace", "output", "manual"})
TRIAGEABLE_STATUSES = frozenset({"failed", "error", "not_run"})


class AnalysisCategory(StrEnum):
    PRODUCT_DEFECT = "product_defect"
    CASE_ERROR = "case_error"
    ENVIRONMENT_ISSUE = "environment_issue"


class AnalysisStatus(StrEnum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"


class VerificationConclusion(StrEnum):
    FIXED = "fixed"
    STILL_FAILING = "still_failing"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class RegressionVerification:
    """一次针对已确认缺陷的回归验证记录。

    结论与复测状态由服务端根据真实执行结果计算，不接受前端手填；记录追加在
    研判上，不修改已确认的缺陷报告正文。
    """

    verification_id: str
    verify_run_id: str
    verify_task_id: str = ""
    verify_project_version: str = ""
    verify_env_name: str = ""
    verify_target_version: str = ""
    verify_target_base_url: str = ""
    verify_revision_ver: int = 1
    verify_result_status: str = ""
    conclusion: str = "inconclusive"
    note: str = ""
    verified_by: str = ""
    verified_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "verification_id": self.verification_id,
            "verify_run_id": self.verify_run_id,
            "verify_task_id": self.verify_task_id,
            "verify_project_version": self.verify_project_version,
            "verify_env_name": self.verify_env_name,
            "verify_target_version": self.verify_target_version,
            "verify_target_base_url": self.verify_target_base_url,
            "verify_revision_ver": self.verify_revision_ver,
            "verify_result_status": self.verify_result_status,
            "conclusion": self.conclusion,
            "note": self.note,
            "verified_by": self.verified_by,
            "verified_at": (
                self.verified_at.isoformat()
                if self.verified_at is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RegressionVerification:
        raw_at = data.get("verified_at")
        verified_at = (
            datetime.fromisoformat(str(raw_at))
            if isinstance(raw_at, str) and raw_at
            else None
        )
        raw_revision = data.get("verify_revision_ver", 1)
        return cls(
            verification_id=str(data.get("verification_id", "")),
            verify_run_id=str(data.get("verify_run_id", "")),
            verify_task_id=str(data.get("verify_task_id", "")),
            verify_project_version=str(data.get("verify_project_version", "")),
            verify_env_name=str(data.get("verify_env_name", "")),
            verify_target_version=str(data.get("verify_target_version", "")),
            verify_target_base_url=str(data.get("verify_target_base_url", "")),
            verify_revision_ver=(
                int(raw_revision)
                if isinstance(raw_revision, int)
                and not isinstance(raw_revision, bool)
                and raw_revision >= 1
                else 1
            ),
            verify_result_status=str(data.get("verify_result_status", "")),
            conclusion=str(data.get("conclusion", "inconclusive")),
            note=str(data.get("note", "")),
            verified_by=str(data.get("verified_by", "")),
            verified_at=verified_at,
        )


@dataclass(frozen=True)
class EvidenceRef:
    """一条判据引用：指向结果里的检查项、HTTP 现场或人工补充的材料。"""

    kind: str
    label: str = ""
    check_name: str = ""
    trace_index: int | None = None
    excerpt: str = ""
    note: str = ""

    @classmethod
    def from_values(
        cls,
        kind: object,
        *,
        label: object = "",
        check_name: object = "",
        trace_index: object = None,
        excerpt: object = "",
        note: object = "",
    ) -> EvidenceRef:
        if not isinstance(kind, str) or kind not in EVIDENCE_KINDS:
            raise InvalidArgument(
                f"evidence kind must be one of {sorted(EVIDENCE_KINDS)}"
            )
        for value, field_name in (
            (label, "label"),
            (check_name, "check_name"),
            (excerpt, "excerpt"),
            (note, "note"),
        ):
            if not isinstance(value, str):
                raise InvalidArgument(
                    f"evidence {field_name} must be a string"
                )
        if trace_index is not None and (
            isinstance(trace_index, bool)
            or not isinstance(trace_index, int)
            or trace_index < 0
        ):
            raise InvalidArgument(
                "evidence trace_index must be a non-negative integer"
            )
        if kind == "http_trace" and trace_index is None:
            raise InvalidArgument(
                "http_trace evidence requires a trace_index"
            )
        if kind == "check" and not check_name and label:
            check_name = label
        return cls(
            kind=kind,
            label=label,
            check_name=check_name,
            trace_index=trace_index,
            excerpt=excerpt,
            note=note,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "check_name": self.check_name,
            "trace_index": self.trace_index,
            "excerpt": self.excerpt,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> EvidenceRef:
        return cls.from_values(
            data.get("kind"),
            label=data.get("label", ""),
            check_name=data.get("check_name", ""),
            trace_index=data.get("trace_index"),
            excerpt=data.get("excerpt", ""),
            note=data.get("note", ""),
        )


@dataclass
class FailureAnalysis:
    """一条执行结果的人工研判。"""

    analysis_id: str
    project_id: str
    run_id: str
    task_id: str
    testpoint_id: str
    revision_ver: int
    task_name: str
    project_version: str
    target_base_url: str
    testpoint_name: str
    result_status: str
    category: AnalysisCategory | None
    status: AnalysisStatus
    basis: str
    suggested_category: AnalysisCategory | None
    model_analysis: str
    evidence: tuple[EvidenceRef, ...]
    expected: str
    actual: str
    repro_steps: str
    environment: str
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    verifications: tuple[RegressionVerification, ...] = ()

    @classmethod
    def create(
        cls,
        *,
        analysis_id: str,
        project_id: str,
        run_id: str,
        task_id: str,
        testpoint_id: str,
        revision_ver: int,
        actor_id: str,
        task_name: str = "",
        project_version: str = "",
        target_base_url: str = "",
        testpoint_name: str = "",
        result_status: str = "",
        category: object = None,
        basis: object = "",
        suggested_category: object = None,
        model_analysis: object = "",
        evidence: object = (),
        expected: object = "",
        actual: object = "",
        repro_steps: object = "",
        environment: object = "",
        now: datetime | None = None,
    ) -> FailureAnalysis:
        _require_text(analysis_id, "analysis_id")
        _require_text(project_id, "project_id")
        _require_text(run_id, "run_id")
        _require_text(task_id, "task_id")
        _require_text(testpoint_id, "testpoint_id")
        _require_revision(revision_ver)
        _require_text(actor_id, "actor_id")
        timestamp = now or utc_now()
        return cls(
            analysis_id=analysis_id,
            project_id=project_id,
            run_id=run_id,
            task_id=task_id,
            testpoint_id=testpoint_id,
            revision_ver=revision_ver,
            task_name=_text(task_name, "task_name"),
            project_version=_text(project_version, "project_version"),
            target_base_url=_text(target_base_url, "target_base_url"),
            testpoint_name=_text(testpoint_name, "testpoint_name"),
            result_status=_text(result_status, "result_status"),
            category=_category(category),
            status=AnalysisStatus.DRAFT,
            basis=_text(basis, "basis"),
            suggested_category=_category(
                suggested_category, field_name="suggested_category"
            ),
            model_analysis=_text(model_analysis, "model_analysis"),
            evidence=_evidence(evidence),
            expected=_text(expected, "expected"),
            actual=_text(actual, "actual"),
            repro_steps=_text(repro_steps, "repro_steps"),
            environment=_text(environment, "environment"),
            created_by=actor_id,
            created_at=timestamp,
            updated_by=actor_id,
            updated_at=timestamp,
        )

    def update_content(
        self,
        *,
        actor_id: str,
        category: object = None,
        basis: object = "",
        suggested_category: object = None,
        model_analysis: object = "",
        evidence: object = (),
        expected: object = "",
        actual: object = "",
        repro_steps: object = "",
        environment: object = "",
        now: datetime | None = None,
    ) -> None:
        if self.status is AnalysisStatus.CONFIRMED:
            raise AnalysisConfirmed(self.analysis_id)
        _require_text(actor_id, "actor_id")
        timestamp = now or utc_now()
        self.category = _category(category)
        self.basis = _text(basis, "basis")
        self.suggested_category = _category(
            suggested_category, field_name="suggested_category"
        )
        self.model_analysis = _text(model_analysis, "model_analysis")
        self.evidence = _evidence(evidence)
        self.expected = _text(expected, "expected")
        self.actual = _text(actual, "actual")
        self.repro_steps = _text(repro_steps, "repro_steps")
        self.environment = _text(environment, "environment")
        self.updated_by = actor_id
        self.updated_at = timestamp

    def confirm(self, actor_id: str, *, now: datetime | None = None) -> None:
        if self.status is AnalysisStatus.CONFIRMED:
            return
        _require_text(actor_id, "actor_id")
        if self.category is None:
            raise InvalidArgument("category is required before confirmation")
        if not self.basis.strip():
            raise InvalidArgument("basis is required before confirmation")
        if self.category is AnalysisCategory.PRODUCT_DEFECT:
            _require_defect_report(self)
        timestamp = now or utc_now()
        self.status = AnalysisStatus.CONFIRMED
        self.confirmed_by = actor_id
        self.confirmed_at = timestamp
        self.updated_by = actor_id
        self.updated_at = timestamp

    def reopen(self, actor_id: str, *, now: datetime | None = None) -> None:
        if self.status is AnalysisStatus.DRAFT:
            return
        _require_text(actor_id, "actor_id")
        self.status = AnalysisStatus.DRAFT
        self.confirmed_by = None
        self.confirmed_at = None
        self.updated_by = actor_id
        self.updated_at = now or utc_now()

    def add_verification(self, verification: RegressionVerification) -> None:
        """追加一条回归验证记录；不影响已确认的缺陷报告正文。"""

        if not isinstance(verification, RegressionVerification):
            raise InvalidArgument(
                "verification must be a RegressionVerification"
            )
        self.verifications = (*self.verifications, verification)
        self.updated_by = verification.verified_by or self.updated_by
        if verification.verified_at is not None:
            self.updated_at = verification.verified_at

    def fingerprint(self) -> str:
        """研判内容的稳定指纹，用来判断运行级报告是否过期。"""

        payload = {
            "analysis_id": self.analysis_id,
            "testpoint_id": self.testpoint_id,
            "revision_ver": self.revision_ver,
            "result_status": self.result_status,
            "status": self.status.value,
            "category": (
                self.category.value if self.category is not None else None
            ),
            "basis": self.basis,
            "suggested_category": (
                self.suggested_category.value
                if self.suggested_category is not None
                else None
            ),
            "model_analysis": self.model_analysis,
            "evidence": [item.to_dict() for item in self.evidence],
            "expected": self.expected,
            "actual": self.actual,
            "repro_steps": self.repro_steps,
            "environment": self.environment,
            "confirmed_by": self.confirmed_by,
            "confirmed_at": (
                self.confirmed_at.isoformat()
                if self.confirmed_at is not None
                else None
            ),
            "updated_by": self.updated_by,
            "updated_at": self.updated_at.isoformat(),
        }
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DefectReport:
    """产品缺陷分类下的报告内容；版本由结果快照提供。"""

    expected: str
    actual: str
    repro_steps: str
    environment: str
    evidence: tuple[EvidenceRef, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ReportBasisItem:
    """生成运行级报告时引用的一条研判及其内容指纹。"""

    testpoint_id: str
    revision_ver: int
    analysis_id: str
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "testpoint_id": self.testpoint_id,
            "revision_ver": self.revision_ver,
            "analysis_id": self.analysis_id,
            "fingerprint": self.fingerprint,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ReportBasisItem:
        return cls(
            testpoint_id=str(data["testpoint_id"]),
            revision_ver=int(data["revision_ver"]),
            analysis_id=str(data["analysis_id"]),
            fingerprint=str(data["fingerprint"]),
        )


@dataclass
class RunAnalysisReport:
    """一次运行最近一次生成的 AI 分析报告。"""

    run_id: str
    project_id: str
    task_id: str
    content: str
    generated_by: str
    generated_at: datetime
    based_on: tuple[ReportBasisItem, ...] = ()

    @classmethod
    def create(
        cls,
        *,
        run_id: str,
        project_id: str,
        task_id: str,
        content: str,
        generated_by: str,
        generated_at: datetime | None = None,
        based_on: Sequence[ReportBasisItem] = (),
    ) -> RunAnalysisReport:
        _require_text(run_id, "run_id")
        _require_text(project_id, "project_id")
        _require_text(task_id, "task_id")
        _require_text(content, "content")
        _require_text(generated_by, "generated_by")
        if isinstance(based_on, (str, bytes)) or not isinstance(
            based_on, Sequence
        ):
            raise InvalidArgument("based_on must be a sequence")
        if not all(isinstance(item, ReportBasisItem) for item in based_on):
            raise InvalidArgument(
                "based_on must contain ReportBasisItem objects"
            )
        return cls(
            run_id=run_id,
            project_id=project_id,
            task_id=task_id,
            content=content,
            generated_by=generated_by,
            generated_at=generated_at or utc_now(),
            based_on=tuple(based_on),
        )


def _require_defect_report(analysis: FailureAnalysis) -> None:
    missing = [
        label
        for label, value in (
            ("expected", analysis.expected.strip()),
            ("actual", analysis.actual.strip()),
            ("repro_steps", analysis.repro_steps.strip()),
            ("environment", analysis.environment.strip()),
            ("evidence", analysis.evidence),
        )
        if not value
    ]
    if missing:
        raise DefectReportIncomplete(
            "product defect requires " + ", ".join(missing)
        )


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f"{field_name} must not be empty")
    return value


def _require_revision(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
    ):
        raise InvalidArgument("revision_ver must be a positive integer")
    return value


def _text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise InvalidArgument(f"{field_name} must be a string")
    return value


def _category(
    value: object, *, field_name: str = "category"
) -> AnalysisCategory | None:
    if value is None:
        return None
    if isinstance(value, AnalysisCategory):
        return value
    if not isinstance(value, str):
        raise InvalidArgument(f"{field_name} must be a string or null")
    try:
        return AnalysisCategory(value)
    except ValueError as exc:
        raise InvalidArgument(
            f"unknown {field_name} {value!r}"
        ) from exc


def _evidence(value: object) -> tuple[EvidenceRef, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise InvalidArgument("evidence must be a sequence")
    if not all(isinstance(item, EvidenceRef) for item in value):
        raise InvalidArgument("evidence must contain EvidenceRef objects")
    return tuple(value)
