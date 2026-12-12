'''执行器：Job 队列、Worker、沙箱与平台适配器接缝。

执行器不建立领域聚合：队列状态、领取与完成由 ``ExecutionStore`` 的短事务
负责，单条修订的执行由 ``RevisionRunner`` 负责，执行结果只随
``TaskExecCompleted`` 事件交给下游。

队列表一次执行一行，``task_run_id`` 是主键，同一任务可以有多条排队或历史
行。状态从待领取到执行中到终态。worker 数量固定，每个循环领取、执行、
产出结论；领取时写入租约，执行期间不续租，租约过期的行可重新领取。
SQLite 第一版是单 worker 轮询，``lease_seconds`` 应覆盖单次执行时间。

worker 领到任务后，把修订按环境签名（平台 kind、运行时版本、平台规范化的
依赖集合）排序，顺序执行。同签名的修订连续，保持当前沙箱复用；签名变化
就重建，不跨任务保活。每条修订新建工作目录和独立进程，单条超时强杀；
环境建不起来时该环境下的修订记 ``not_run``，杀不掉沙箱就丢弃换新。

沙箱端口只管生命周期、文件进出、执行命令和退出码输出，不知道 pytest；
平台适配器按实现声明的 kind 注册到 PlatformRegistry，执行器按 kind 选择，
不直接依赖 pytest。本地子进程沙箱用于开发和测试；镜像选择与容器资源限额
收在 Docker 沙箱工厂里，实现在同一端口后面。
'''

from .errors import (
    BindingUnavailable,
    EnvironmentBuildFailed,
    ExecError,
    ExecutionNotFound,
    ExecutionTimeout,
    ImplementationMissing,
    InvalidArgument,
    PlatformNotSupported,
    RevisionNotFound,
    RevisionNotFrozen,
    SandboxBroken,
    TaskNotExecutable,
    TaskNotFound,
)
from .executor import Executor
from .platforms import PlatformRegistry
from .records import (
    ExecutionStatus,
    PlatformResult,
    QueueEntry,
    RevisionOutcome,
    TaskDetail,
    TaskItem,
)
from .runner import RevisionRunner
from .store import ExecutionStore, exec_queue, metadata

__all__ = [
    'BindingUnavailable',
    'EnvironmentBuildFailed',
    'ExecError',
    'ExecutionNotFound',
    'ExecutionStatus',
    'ExecutionStore',
    'ExecutionTimeout',
    'Executor',
    'ImplementationMissing',
    'InvalidArgument',
    'PlatformNotSupported',
    'PlatformRegistry',
    'PlatformResult',
    'QueueEntry',
    'RevisionNotFound',
    'RevisionNotFrozen',
    'RevisionOutcome',
    'RevisionRunner',
    'SandboxBroken',
    'TaskDetail',
    'TaskItem',
    'TaskNotExecutable',
    'TaskNotFound',
    'exec_queue',
    'metadata',
]
