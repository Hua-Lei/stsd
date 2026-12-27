'''跨模块共用的最小设施。

这里只放不属于任何业务模块、且被多个模块共同需要的东西：事件发布端口、
消息总线、执行结果与留证值对象，以及 docs/contracts/ 里那些跨模块形状。
业务概念一律归各自模块，不往这里堆。
'''

from stsd.shared.events import (
    EventPublisher,
    MessageBus,
    NullPublisher,
    RecordingPublisher,
    TaskExecCompleted,
    TaskStarted,
)
from stsd.shared.execution import (
    CheckResult,
    CheckStatus,
    HttpTrace,
    PerformanceMetrics,
    RevisionResult,
    RevisionStatus,
)
from stsd.shared.implementation import (
    File,
    Implementation,
    InvalidImplementation,
    K6Implementation,
    Package,
    PytestImplementation,
    hash_content,
    package_from_files,
    parse_implementation,
    validate_implementation,
)

__all__ = [
    'CheckResult',
    'CheckStatus',
    'EventPublisher',
    'File',
    'HttpTrace',
    'Implementation',
    'InvalidImplementation',
    'K6Implementation',
    'MessageBus',
    'NullPublisher',
    'Package',
    'PerformanceMetrics',
    'PytestImplementation',
    'RecordingPublisher',
    'RevisionResult',
    'RevisionStatus',
    'TaskExecCompleted',
    'TaskStarted',
    'hash_content',
    'package_from_files',
    'parse_implementation',
    'validate_implementation',
]
