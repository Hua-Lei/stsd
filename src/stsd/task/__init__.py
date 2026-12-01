"""任务上下文：计划（planning）与结果（results）。

planning 只管理任务的测试点修订引用与锁定状态；results 只保存
``TaskExecCompleted`` 交回的结论。两者共享 ``task_id``，但不共享聚合或
事务；``TaskApp`` 只是把两个子应用放在同一个对象上。
"""

from . import planning, results
from .app import TaskApp, build_task_app

__all__ = [
    "TaskApp",
    "build_task_app",
    "planning",
    "results",
]
