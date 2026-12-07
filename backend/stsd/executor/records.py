'''执行器内部传递的数据结构。

这些是排队、执行和事件组装之间传递的普通 DTO，不是领域聚合；没有业务
方法，不变量由 SQL 约束和调用方负责。
'''

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from stsd.shared.implementation import Implementation

QueueStatus = Literal['pending', 'running', 'done', 'failed']
RevisionStatus = Literal['passed', 'failed', 'error', 'not_run']
PlatformStatus = Literal['passed', 'failed', 'error']
RevisionKey = tuple[str, int]


@dataclass(frozen=True)
class EnvironmentSignature:
    '''决定沙箱复用和创建的环境描述。

    ``dependencies`` 是平台自己规范化的依赖签名；``sandbox_image`` 是给
    沙箱工厂的基础镜像提示，进程沙箱可以忽略。
    '''

    kind: str
    dependencies: tuple[str, ...]
    sandbox_image: str | None = None

    def sort_key(self) -> tuple[str, tuple[str, ...], str]:
        return (self.kind, self.dependencies, self.sandbox_image or '')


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
    '''执行器读取任务时需要的清单信息。'''

    task_id: str
    project_id: str
    project_version: str
    status: str
    items: tuple[TaskItem, ...]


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


@dataclass(frozen=True)
class RevisionOutcome:
    '''单条修订的最终结论，内部用于组装事件。'''

    testpoint_id: str
    revision_ver: int
    status: RevisionStatus
    output: str
    duration_ms: float = 0.0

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
    def from_entry(cls, entry: QueueEntry) -> 'ExecutionStatus':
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
