"""执行控制端口：开始、心跳、取消检查。

执行器订阅者在开始执行前调用 ``begin``，执行器在每个测试点之前调用
``checkpoint``。它不改变事件总线的设计，只是在执行边界上提供两个动作：

- 刷新心跳：多进程部署时证明“所属进程还活着”；
- 返回取消标记：用户请求取消后，执行器在下一个测试点前停下。
"""

from __future__ import annotations

from typing import Protocol


class RunControlPort(Protocol):
    def begin(self, run_id: str, project_id: str) -> bool:
        """标记执行器真正开始；False 表示这条 run 已不属于本进程或已结束。"""
        ...

    def checkpoint(self, run_id: str, project_id: str) -> bool:
        """刷新心跳并返回“是否应停止执行”；True 表示已取消/已被回收。"""
        ...
