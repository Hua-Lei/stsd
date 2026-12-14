"""任务上下文：计划（planning）、结果（results）与失败研判（analysis）。

planning 只管理任务的测试点修订引用与锁定状态；results 只保存
``TaskExecCompleted`` 交回的结论；analysis 引用结果，保存人工判定。
三者共享 ``task_id``，但不共享聚合或事务；``TaskApp`` 只是把三个子应用
放在同一个对象上。
"""

from . import analysis, planning, results
from .app import TaskApp, build_task_app

__all__ = [
    "TaskApp",
    "analysis",
    "build_task_app",
    "planning",
    "results",
]
