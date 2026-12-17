'''任务队列消费。

``TaskQueueWorker`` 只负责领取队列、调用执行回调、发布完成事件和写回
队列终态；具体任务执行由注入的 ``run_task`` 完成。这样执行器编排不必
持有线程和队列轮询细节。
'''

from __future__ import annotations

import logging
import os
import socket
import threading
from collections.abc import Callable
from datetime import datetime
from uuid import uuid4

from stsd.shared.events import EventPublisher, TaskExecCompleted

from .records import QueueEntry
from .store import ExecutionStore, utc_now

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]
RunTask = Callable[[QueueEntry], TaskExecCompleted]


class TaskQueueWorker:
    '''单进程内的任务队列消费者。'''

    def __init__(
        self,
        *,
        store: ExecutionStore,
        publisher: EventPublisher,
        run_task: RunTask,
        clock: Clock = utc_now,
        worker_id: str | None = None,
        poll_interval: float = 1.0,
        lease_seconds: float = 600.0,
    ) -> None:
        self._store = store
        self._publisher = publisher
        self._run_task = run_task
        self._clock = clock
        self._worker_id = worker_id or _new_worker_id()
        self._poll_interval = max(poll_interval, 0.01)
        self._lease_seconds = lease_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> bool:
        '''领取并执行一条任务；没有可领取的任务时返回 False。'''
        entry = self._store.claim(
            worker_id=self._worker_id,
            lease_seconds=self._lease_seconds,
            now=self._clock(),
        )
        if entry is None:
            return False

        try:
            event = self._run_task(entry)
            # 先发布事件，再把队列行标为完成；重复执行是 at-least-once。
            self._publisher.publish(event)
            if not self._store.mark_done(
                task_run_id=entry.task_run_id,
                worker_id=self._worker_id,
                now=self._clock(),
            ):
                logger.warning(
                    'task run %s finished but its lease was already lost',
                    entry.task_run_id,
                )
        except Exception as exc:
            logger.exception(
                'execution of task %s run %s failed',
                entry.task_id,
                entry.task_run_id,
            )
            try:
                self._store.mark_failed(
                    task_run_id=entry.task_run_id,
                    worker_id=self._worker_id,
                    error=f'{type(exc).__name__}: {exc}',
                    now=self._clock(),
                )
            except Exception:
                logger.exception(
                    'failed to mark task %s run %s as failed',
                    entry.task_id,
                    entry.task_run_id,
                )
        return True

    def start(self) -> None:
        '''启动后台轮询线程；重复调用安全。'''
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, name='stsd-executor', daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float | None = None) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                worked = self.run_once()
            except Exception:
                logger.exception('executor loop failed')
                worked = False
            if not worked:
                self._stop_event.wait(self._poll_interval)


def _new_worker_id() -> str:
    return f'{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}'
