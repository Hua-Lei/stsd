"""任务上下文：计划（planning）+ 结果（results）。

- ``planning``：任务清单聚合、锁定、发起执行（原 ``stsd.tasklist``）；
- ``results``：执行记录、证据、对比（原 ``stsd.results``）；
- ``TaskApp``：两组合并后的统一入口，``ctx.task.start_task(...)`` 与
  ``ctx.task.get_run(...)`` 都可以直接调用。

两个子模块仍是独立的聚合与事务边界：合并的是“上下文与对外入口”，
不是把执行证据塞进清单聚合。
"""

from . import planning, results
from .app import (
    PlanningUnitOfWork,
    ResultsUnitOfWork,
    TaskApp,
    build_task_app,
)

__all__ = [
    "PlanningUnitOfWork",
    "ResultsUnitOfWork",
    "TaskApp",
    "build_task_app",
    "planning",
    "results",
]
