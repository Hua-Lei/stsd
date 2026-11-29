'''事件发布端口与进程内消息总线。

模块只依赖 ``EventPublisher``：它只能宣告“这件事发生了”，不知道谁在监听，
也接触不到处理器注册表。注册表归组装根（``stsd.bootstrap``）持有。

发布时机由工作单元保证：``commit()`` 成功之后才发布，否则订阅者可能对一个
随后被回滚的事实做出反应。``publish`` 不返回任何结果，因此以后改成异步派发
时调用方不需要改动。
'''

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from stsd.shared.execution_contract import ExecutionOutcome

logger = logging.getLogger(__name__)

Handler = Callable[[object], None]


@dataclass(frozen=True)
class TaskStarted:
    """任务清单已锁定并请求执行；执行器订阅这个事件。

    ``execution_id`` 在 ``StartTask`` 里生成，并直接作为 ``runs.run_id``；
    它也是整条链路的幂等键，执行器必须原样带回到 ``TaskExecCompleted``。
    """

    execution_id: str
    project_id: str
    task_id: str
    environment_name: str
    base_url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    variables: Mapping[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 6.0
    kind: str = "MANUAL"
    source_run_id: str | None = None


@dataclass(frozen=True)
class TaskExecCompleted:
    """执行器完成（或整体失败）后发布；结果系统订阅这个事件。

    ``snapshot`` 是执行时读取的锁定清单快照，结果系统用它计算 Run 的
    清单指纹并保存实现快照。``execution_id`` 与 ``TaskStarted`` 相同，
    结果系统用它定位 ``StartTask`` 时登记的那条 ``RUNNING`` 记录。
    """

    execution_id: str
    project_id: str
    snapshot: Any
    outcome: ExecutionOutcome | None
    error_message: str | None
    environment_name: str
    base_url: str
    timeout_seconds: float = 6.0
    kind: str = "MANUAL"
    source_run_id: str | None = None


@runtime_checkable
class EventPublisher(Protocol):
    def publish(self, event: object) -> None:
        '''发布一个已经发生的事实。

        在发布方的事务提交之后调用。返回时不保证订阅者已处理完成，也不保证
        处理成功，所以发布方不应依赖它的结果。
        '''
        ...


class NullPublisher:
    '''什么也不做的发布者。

    Access 与用例库目前都没有领域事件，默认装配用它。它也是测试里最省事的
    替身：需要断言事件内容时改用 ``RecordingPublisher``。
    '''

    def publish(self, event: object) -> None:
        return None


class RecordingPublisher:
    '''把事件记在列表里，供测试断言。'''

    def __init__(self) -> None:
        self.events: list[object] = []

    def publish(self, event: object) -> None:
        self.events.append(event)


class MessageBus:
    '''进程内同步总线。

    订阅者抛出异常时只记日志并继续：发布方的事务已经提交，不该因为下游失败
    而被判定为失败。需要“不丢事件”时的下一步是事务性发件箱（事件与业务数据
    同事务落库，提交后派发，失败可重试），而不是换一个总线实现。
    '''

    def __init__(
        self,
        handlers: Mapping[type, Sequence[Handler]] | None = None,
    ) -> None:
        self._handlers: dict[type, list[Handler]] = {
            event_type: list(hs) for event_type, hs in (handlers or {}).items()
        }

    def subscribe(self, event_type: type, handler: Handler) -> None:
        self._handlers.setdefault(event_type, []).append(handler)

    def publish(self, event: object) -> None:
        for handler in self._handlers.get(type(event), ()):
            try:
                handler(event)
            except Exception:
                logger.exception(
                    'event handler %r failed for %r', handler, event
                )


_STOP = object()


class AsyncEventBus:
    """后台线程派发的进程内事件总线。

    ``publish`` 只把事件放入队列，立即返回；订阅者在独立线程中依次执行。
    适合“请求立即返回、执行在后台完成”的同步 HTTP 场景。

    ``wait_idle()`` 等待当前队列（包括订阅者处理过程中派生的新事件）全部
    处理完，主要用于命令行试运行和测试。
    """

    def __init__(
        self, handlers: Mapping[type, Sequence[Handler]] | None = None
    ) -> None:
        self._handlers: dict[type, list[Handler]] = {
            event_type: list(hs) for event_type, hs in (handlers or {}).items()
        }
        self._queue: queue.Queue[object] = queue.Queue()
        self._thread = threading.Thread(
            target=self._run, name='async-event-bus', daemon=True
        )
        self._thread.start()

    def subscribe(self, event_type: type, handler: Handler) -> None:
        self._handlers.setdefault(event_type, []).append(handler)

    def publish(self, event: object) -> None:
        self._queue.put(event)

    def wait_idle(self) -> None:
        """等待已发布事件全部处理完（含处理过程中派生的新事件）。"""

        self._queue.join()

    def shutdown(self) -> None:
        self._queue.put(_STOP)
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while True:
            event = self._queue.get()
            try:
                if event is _STOP:
                    return
                for handler in self._handlers.get(type(event), ()):
                    try:
                        handler(event)
                    except Exception:
                        logger.exception(
                            'event handler %r failed for %r', handler, event
                        )
            finally:
                self._queue.task_done()

