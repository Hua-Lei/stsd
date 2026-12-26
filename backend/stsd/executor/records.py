'''执行器内部传递的数据结构。

这些是排队、执行和事件组装之间传递的普通 DTO，不是领域聚合；没有业务
方法，不变量由 SQL 约束和调用方负责。
'''

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from stsd.shared.execution import (
    OUTCOME_KINDS,
    CheckResult,
    HttpTrace,
    OutcomeKind,
    PerformanceMetrics,
    classify_revision_outcome,
    summarize_outcome_reason,
)
from stsd.shared.implementation import Implementation

QueueStatus = Literal['pending', 'running', 'done', 'failed']
RevisionStatus = Literal['passed', 'failed', 'error', 'not_run']
PlatformStatus = Literal['passed', 'failed', 'error']
RevisionKey = tuple[str, int]


@dataclass(frozen=True)
class EnvironmentSignature:
    '''决定沙箱复用和创建的环境描述。

    只描述平台声明的运行环境；镜像选择与资源限额属于沙箱工厂的实现细节。
    ``dependencies`` 是平台自己规范化的依赖签名。
    '''

    kind: str
    runtime_version: str
    dependencies: tuple[str, ...]

    def sort_key(self) -> tuple[str, str, tuple[str, ...]]:
        return (self.kind, self.runtime_version, self.dependencies)


@dataclass(frozen=True)
class TaskItem:
    '''任务清单中的一条修订引用，seq 决定展示与结果顺序。'''

    seq: int
    testpoint_id: str
    revision_ver: int
    content_hash: str | None = None

    @property
    def key(self) -> RevisionKey:
        return (self.testpoint_id, self.revision_ver)


@dataclass(frozen=True)
class TaskDetail:
    '''执行器读取任务时需要的清单信息。

    ``config_snapshot`` 是任务锁定时固化的环境配置完整副本；执行器只读
    快照，不再根据 ``project_id`` 去读实时项目配置。没有快照的历史任务
    按 ``env_id``（再回落到默认环境）读取实时配置。
    '''

    task_id: str
    project_id: str
    project_version: str
    status: str
    items: tuple[TaskItem, ...]
    env_id: str | None = None
    config_snapshot: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class RevisionDetail:
    '''一条修订的执行所需信息；实现声明不含文件内容。'''

    testpoint_id: str
    revision_ver: int
    project_id: str
    status: str
    implementation: Implementation | None
    testpoint_deleted: bool = False


@dataclass(frozen=True)
class RevisionInput:
    '''交给 Runner 的单条修订执行输入。'''

    testpoint_id: str
    revision_ver: int
    implementation: Implementation
    files: Mapping[str, str]
    bindings: Mapping[str, str]

    @property
    def key(self) -> RevisionKey:
        return (self.testpoint_id, self.revision_ver)


@dataclass(frozen=True)
class PlatformResult:
    '''平台适配器跑完一条修订后给出的结论。'''

    status: PlatformStatus
    output: str = ''
    checks: tuple[CheckResult, ...] = ()
    http_traces: tuple[HttpTrace, ...] = ()
    perf_metrics: PerformanceMetrics | None = None


@dataclass(frozen=True)
class RevisionOutcome:
    '''单条修订的最终结论，内部用于组装事件。'''

    testpoint_id: str
    revision_ver: int
    status: RevisionStatus
    output: str
    duration_ms: float = 0.0
    checks: tuple[CheckResult, ...] = ()
    http_traces: tuple[HttpTrace, ...] = ()
    outcome_kind: OutcomeKind | None = None
    outcome_reason: str = ''
    perf_metrics: PerformanceMetrics | None = None

    def __post_init__(self) -> None:
        resolved_kind = self.outcome_kind
        if resolved_kind not in OUTCOME_KINDS:
            resolved_kind = classify_revision_outcome(
                self.status,
                output=self.output,
                checks=self.checks,
                http_traces=self.http_traces,
            )
            object.__setattr__(self, 'outcome_kind', resolved_kind)
        if not self.outcome_reason:
            object.__setattr__(
                self,
                'outcome_reason',
                summarize_outcome_reason(
                    resolved_kind,
                    status=self.status,
                    output=self.output,
                    checks=self.checks,
                    http_traces=self.http_traces,
                ),
            )

    @property
    def key(self) -> RevisionKey:
        return (self.testpoint_id, self.revision_ver)


@dataclass(frozen=True)
class QueueEntry:
    '''队列表的一行；只描述调度状态，不携带执行结果。'''

    task_id: str
    task_run_id: str
    project_id: str
    status: QueueStatus
    worker_id: str | None
    lease_until: datetime | None
    created_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    published_at: datetime | None
    last_error: str | None


@dataclass(frozen=True)
class ExecutionStatus:
    '''任务最近一次执行的队列状态，供 HTTP 读接口使用。'''

    task_run_id: str
    task_id: str
    project_id: str
    status: QueueStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    last_error: str | None

    @classmethod
    def from_entry(cls, entry: QueueEntry) -> ExecutionStatus:
        return cls(
            task_run_id=entry.task_run_id,
            task_id=entry.task_id,
            project_id=entry.project_id,
            status=entry.status,
            created_at=entry.created_at,
            started_at=entry.started_at,
            finished_at=entry.finished_at,
            last_error=entry.last_error,
        )


@dataclass(frozen=True)
class CommandResult:
    '''沙箱里一次命令执行的原始结果。'''

    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
