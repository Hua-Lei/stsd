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
        poll_interval: float = 0.2,
        lease_seconds: float = 600.0,
        concurrency: int = 1,
    ) -> None:
        self._store = store
        self._publisher = publisher
        self._run_task = run_task
        self._clock = clock
        self._worker_id = worker_id or _new_worker_id()
        self._poll_interval = max(poll_interval, 0.01)
        self._lease_seconds = lease_seconds
        self._concurrency = max(1, concurrency)
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def wake(self) -> None:
        '''入队后立即唤醒空闲 worker，避免空等轮询间隔。'''
        self._wake_event.set()

    def run_once(self, worker_id: str | None = None) -> bool:
        '''领取并执行一条任务；没有可领取的任务时返回 False。'''
        active_id = worker_id or self._worker_id
        entry = self._store.claim(
            worker_id=active_id,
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
                worker_id=active_id,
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
                    worker_id=active_id,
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
        if any(thread.is_alive() for thread in self._threads):
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._threads = []
        for idx in range(self._concurrency):
            wid = (
                self._worker_id
                if self._concurrency == 1
                else f'{self._worker_id}-{idx}'
            )
            thread = threading.Thread(
                target=self._loop,
                args=(wid,),
                name=f'stsd-executor-{idx}',
                daemon=True,
            )
            self._threads.append(thread)
            thread.start()

    def stop(self, timeout: float | None = None) -> None:
        self._stop_event.set()
        self._wake_event.set()
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=timeout)
        self._threads = []

    def _loop(self, worker_id: str) -> None:
        while not self._stop_event.is_set():
            self._wake_event.clear()
            try:
                worked = self.run_once(worker_id)
            except Exception:
                logger.exception('executor loop failed')
                worked = False
            if not worked and not self._stop_event.is_set():
                self._wake_event.wait(self._poll_interval)


def _new_worker_id() -> str:
    return f'{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}'
