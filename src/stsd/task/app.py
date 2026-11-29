"""任务上下文的应用入口：计划（planning）与结果（results）的统一门面。

两个子模块各自保留聚合、仓储与工作单元，事务边界互不共享；`TaskApp` 只是
把它们的用例入口放在同一个对象上，方便调用方按“一个任务”的视角使用：

```python
ctx.task.start_task(StartTask(...))       # planning
ctx.task.get_run(GetRun(...))             # results
ctx.task.planning.create_task(...)    # 也可以显式走子模块
```

``TaskApp`` 用 ``__getattr__`` 做转发：两个子应用的方法名没有冲突，
调用方不必记住某个命令属于哪个子模块。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from .planning import PlanningApp, build_planning_app
from .planning.ports import (
    ExecutionLedgerPort,
    ProjectVersionLookup,
    RunHistoryPort,
    TaskExecutionStatusPort,
    TestPointLibraryPort,
)
from .results import ResultsApp, build_results_app

# 计时的两个子模块都叫 UnitOfWork；在任务上下文里用带前缀的别名区分。
from .planning import SqlAlchemyUnitOfWork as PlanningUnitOfWork
from .results import SqlAlchemyUnitOfWork as ResultsUnitOfWork


@dataclass(frozen=True)
class TaskApp:
    """一个任务上下文的两组用例：计划与结果。

    两个子应用的方法都可以直接在 ``TaskApp`` 上调用（见 ``__getattr__``）。
    """

    planning: PlanningApp
    results: ResultsApp

    def __getattr__(self, name: str) -> Any:
        """把命令转发给子应用：``task.start_task`` / ``task.get_run``。"""

        if name in ("planning", "results") or name.startswith("__"):
            raise AttributeError(name)
        for key in ("planning", "results"):
            app = self.__dict__.get(key)
            if app is not None and hasattr(app, name):
                return getattr(app, name)
        raise AttributeError(
            f"{type(self).__name__!r} 没有 {name!r}；"
            "可选命令见 planning / results 两个子应用"
        )


def build_task_app(
    session_factory: sessionmaker[Session],
    testpoints: TestPointLibraryPort,
    project_versions: ProjectVersionLookup,
    history: RunHistoryPort | None = None,
    *,
    executions: TaskExecutionStatusPort | None = None,
    ledger: ExecutionLedgerPort,
    publisher: Any,
) -> TaskApp:
    """装配任务上下文：计划子模块 + 结果子模块（不绑定项目）。"""

    return TaskApp(
        planning=build_planning_app(
            session_factory,
            testpoints,
            project_versions,
            history,
            executions=executions,
            ledger=ledger,
            publisher=publisher,
        ),
        results=build_results_app(session_factory),
    )


__all__ = [
    "PlanningUnitOfWork",
    "ResultsUnitOfWork",
    "TaskApp",
    "build_task_app",
]
