"""结果子模块的命令与读请求对象。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from stsd.shared.execution import RevisionResult


@dataclass(frozen=True)
class RecordTaskResults:
    """把一次 ``TaskExecCompleted`` 的内容保存下来。

    ``task_name`` / ``project_version`` 是任务在执行时的快照；
    ``testpoint_names`` 以 ``(testpoint_id, revision_ver)`` 为键补充
    修订标题。调用方没有提供时，服务层用 ``task_id`` 和空串兜底。
    """

    task_id: str
    run_id: str
    results: tuple[RevisionResult, ...]
    task_name: str = ""
    project_version: str = ""
    target_base_url: str = ""
    env_name: str = ""
    target_version: str = ""
    testpoint_names: Mapping[tuple[str, int], str] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class GetRun:
    run_id: str


@dataclass(frozen=True)
class ListRuns:
    task_id: str | None = None
    limit: int = 50
    task_ids: tuple[str, ...] | None = None


@dataclass(frozen=True)
class CompareRuns:
    """按 testpoint_id 对齐两次执行并计算状态变化。"""

    base_run_id: str
    target_run_id: str


@dataclass(frozen=True)
class GetRevisionTraces:
    """按需读取一条修订的 HTTP 现场证据。"""

    run_id: str
    testpoint_id: str
    revision_ver: int
