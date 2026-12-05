"""一次执行的结果记录。

结果模块只保存执行器通过 ``TaskExecCompleted`` 交回的事实：本次执行是哪
个任务的哪一次（``task_id`` / ``run_id``），以及每条修订的结论、原始输出
和耗时。它不推断执行环境，不生成计划快照，也不解析输出格式。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from ...common import utc_now
from .errors import InvalidEvent


class ResultStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    NOT_RUN = "not_run"


@dataclass
class RevisionResultRecord:
    """某条修订在一次执行中的结论。"""

    position: int
    testpoint_id: str
    revision_ver: int
    status: ResultStatus
    output: str
    duration_ms: float

    @property
    def key(self) -> tuple[str, int]:
        return (self.testpoint_id, self.revision_ver)

    @classmethod
    def from_values(
        cls,
        position: int,
        testpoint_id: str,
        revision_ver: int,
        status: object,
        output: str,
        duration_ms: float,
    ) -> "RevisionResultRecord":
        if not isinstance(position, int) or position < 0:
            raise InvalidEvent("result position must be a non-negative integer")
        if not isinstance(testpoint_id, str) or not testpoint_id:
            raise InvalidEvent("testpoint_id must be a non-empty string")
        if (
            isinstance(revision_ver, bool)
            or not isinstance(revision_ver, int)
            or revision_ver < 1
        ):
            raise InvalidEvent("revision_ver must be a positive integer")
        if not isinstance(output, str):
            raise InvalidEvent("output must be a string")
        if (
            isinstance(duration_ms, bool)
            or not isinstance(duration_ms, (int, float))
            or duration_ms < 0
        ):
            raise InvalidEvent("duration_ms must be a non-negative number")
        try:
            normalized_status = ResultStatus(status)
        except ValueError as exc:
            raise InvalidEvent(
                f"unknown revision status {status!r}"
            ) from exc
        return cls(
            position=position,
            testpoint_id=testpoint_id,
            revision_ver=revision_ver,
            status=normalized_status,
            output=output,
            duration_ms=float(duration_ms),
        )


@dataclass
class RunRecord:
    """一次执行的全部修订结论；``run_id`` 就是执行器给的 ``task_run_id``。"""

    run_id: str
    task_id: str
    received_at: datetime
    results: list[RevisionResultRecord] = field(default_factory=list)

    @classmethod
    def create(
        cls,
        run_id: str,
        task_id: str,
        results: Sequence[RevisionResultRecord],
        *,
        received_at: datetime | None = None,
    ) -> "RunRecord":
        if not isinstance(run_id, str) or not run_id:
            raise InvalidEvent("run_id must be a non-empty string")
        if not isinstance(task_id, str) or not task_id:
            raise InvalidEvent("task_id must be a non-empty string")
        if not all(isinstance(item, RevisionResultRecord) for item in results):
            raise InvalidEvent("results must be RevisionResultRecord objects")

        records = list(results)
        keys = [record.key for record in records]
        if len(keys) != len(set(keys)):
            raise InvalidEvent("duplicate revision in one execution result")

        return cls(
            run_id=run_id,
            task_id=task_id,
            received_at=received_at or utc_now(),
            results=records,
        )

    def counts(self) -> dict[str, int]:
        """按状态计数；只统计事件里实际出现的条目。"""

        counts = {
            "total": len(self.results),
            "passed": 0,
            "failed": 0,
            "error": 0,
            "not_run": 0,
        }
        for result in self.results:
            counts[result.status.value] += 1
        return counts
