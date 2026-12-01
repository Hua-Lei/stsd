"""结果子模块的命令与读请求对象。"""

from __future__ import annotations

from dataclasses import dataclass

from stsd.shared.events import RevisionResult


@dataclass(frozen=True)
class RecordTaskResults:
    """把一次 ``TaskExecCompleted`` 的内容保存下来。"""

    task_id: str
    run_id: str
    results: tuple[RevisionResult, ...]


@dataclass(frozen=True)
class GetRun:
    run_id: str


@dataclass(frozen=True)
class ListRuns:
    task_id: str | None = None
    limit: int = 50
