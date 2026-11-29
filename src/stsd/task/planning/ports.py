"""任务清单依赖的外部端口（Port）。

任务清单不直连用例库或执行结果表，只认接口。这里使用用例库的术语：
TestPoint / Revision；软件发布版本统一称为 ``project_version``。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from stsd.shared.task_contract import (
    DurationStat,
    ItemLastResult,
    LastRun,
    TaskPlanSnapshot,
    TaskPlanSnapshotItem,
    TaskPlanSnapshotPort,
)

# 测试点修订的完整标识：(testpoint_id, revision_ver)
RevisionKey = tuple[str, int]


# ---------------------------------------------------------------------------
# Access 端口
# ---------------------------------------------------------------------------
class ProjectVersionLookup(Protocol):
    """向 Access 确认“某项目有没有某个 proj_ver”。

    端口只读不可变事实，必须在任务清单写操作之前调用；实现方自持只读
    事务，不参与任务清单的事务。
    """

    def project_version_exists(self, project_id: str, proj_ver: str) -> bool:
        '''项目版本存在返回 True，否则返回 False。'''
        ...


# ---------------------------------------------------------------------------
# 用例库端口
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RevisionRecord:
    """某个测试点的一条修订。"""

    testpoint_id: str
    revision_ver: int
    title: str

    @property
    def revision_key(self) -> RevisionKey:
        return (self.testpoint_id, self.revision_ver)


@dataclass(frozen=True)
class TestPointBrief:
    """测试点的展示信息。"""

    testpoint_id: str
    title: str


@dataclass(frozen=True)
class RevisionOutcome:
    """修订解析结果：要么拿到修订，要么拿到失败码。"""

    revision: RevisionRecord | None = None
    code: str | None = None  # TESTPOINT_NOT_FOUND | NO_APPLICABLE_REVISION

    @property
    def ok(self) -> bool:
        return self.revision is not None


class TestPointLibraryPort(Protocol):
    """用例库对外提供的只读查询能力。"""

    def resolve_revisions(
        self, testpoint_ids: Sequence[str], project_version: str
    ) -> dict[str, RevisionOutcome]:
        """解析每个测试点应使用的修订。

        真实用例库当前返回最新已冻结修订；不存在返回 ``TESTPOINT_NOT_FOUND``，
        没有可用修订返回 ``NO_APPLICABLE_REVISION``。
        """
        ...

    def get_revisions(
        self, refs: Sequence[RevisionKey]
    ) -> dict[RevisionKey, RevisionRecord | None]:
        """按 ``(testpoint_id, revision_ver)`` 精确取修订；不存在返回 None。"""
        ...

    def get_testpoint_briefs(
        self, testpoint_ids: Sequence[str]
    ) -> dict[str, TestPointBrief]:
        """返回存在的测试点的展示信息；不存在的 id 不放入结果。"""
        ...

    def get_testpoint_payload(
        self, testpoint_id: str, revision_ver: int
    ) -> Any | None:
        """按 ``testpoint_id + revision_ver`` 取实现正文。

        返回 None 表示测试点或修订不存在。正文的格式暂不约定；TaskList
        只负责取回并计算内容指纹，执行器是否能执行由执行器适配层决定。
        """
        ...


# ---------------------------------------------------------------------------
# 执行输入快照（DTO 与端口定义在 shared.task_contract，这里重导出）
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 执行结果端口
# ---------------------------------------------------------------------------
class RunHistoryPort(Protocol):
    """执行结果只读端口。任务清单永远不写它。

    取数范围是**整个项目、跨任务**，且**不按修订或项目版本过滤**：
    返回最近一条事实连同它的修订/版本坐标，由 ``preview`` 判断是否适用。
    """

    def get_last_results(
        self, project_id: str, testpoint_ids: Sequence[str]
    ) -> dict[str, LastRun | None]:
        """每个测试点在全项目范围内最近一次结果明细。"""
        ...

    def get_duration_stats(
        self,
        project_id: str,
        testpoint_ids: Sequence[str],
        window_days: int = 30,
    ) -> dict[str, DurationStat]:
        """窗口内已完成执行的耗时中位数；没有样本时 samples=0。"""
        ...


# ---------------------------------------------------------------------------
# 执行登记端口（两段式的前半段）
# ---------------------------------------------------------------------------
class ExecutionLedgerPort(Protocol):
    """发起执行时“占一个执行位”。

    ``reserve`` 不执行用例、不读快照、不发布事件，只在结果库里插入一条
    ``RUNNING`` 记录，并由数据库的部分唯一索引保证“同一任务同一时刻最多
    一个执行中”。``close`` 由结果系统在收尾时调用，放在同一端口上是为了让
    “谁负责收尾”在契约层面有答案。
    """

    def reserve(
        self,
        *,
        execution_id: str,
        project_id: str,
        task_id: str,
        plan_rev: int,
        content_hash: str | None,
        project_version: str,
        kind: str,
        environment_name: str,
        base_url: str,
        timeout_seconds: float,
        source_run_id: str | None,
        total_items: int,
    ) -> bool:
        """登记一次执行；该任务已有 RUNNING 执行时返回 False。"""
        ...

    def close(
        self,
        *,
        project_id: str,
        run_id: str,
        status: str,
        summary: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> bool:
        """把一条 RUNNING 收尾为终态；已不是 RUNNING 时返回 False。"""
        ...

    def mark_dispatched(self, project_id: str, run_id: str) -> bool:
        """记录事件已经成功入队；清理线程据此区分“卡住”和“从未派发”。"""
        ...

    def active_execution(
        self, project_id: str, task_id: str
    ) -> dict[str, Any] | None:
        """当前任务上正在跑/排队的那条执行，用于 TASK_BUSY 的详细信息。"""
        ...


# ---------------------------------------------------------------------------
# 任务执行状态端口（派生读模型；ItemLastResult 定义在 shared）
# ---------------------------------------------------------------------------
class TaskExecutionStatusPort(Protocol):
    """派生状态的只读来源：不存状态列，由执行记录算出来。"""

    def task_statuses(
        self, project_id: str, task_ids: Sequence[str]
    ) -> dict[str, str]:
        """每个任务最近一条 run 的 status；排队中返回 ``QUEUED``。"""
        ...

    def task_successes(
        self, project_id: str, task_ids: Sequence[str]
    ) -> dict[str, str]:
        """每个任务最近一次成功执行的时间；没有则为空。"""
        ...

    def latest_item_execrec(
        self, project_id: str, task_id: str, revisions: Mapping[str, int]
    ) -> dict[str, ItemLastResult]:
        """本任务内、指定修订的最近一次已完成条目执行记录与最近一次通过。

        ``revisions`` 是 ``{testpoint_id: revision_ver}``，由当前计划条目的
        修订号决定；不同测试点可以 pin 不同修订。``ABORTED`` 没有条目证据，
        不参与条目级结果。
        """
        ...
