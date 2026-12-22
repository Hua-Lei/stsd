'''执行器运行时配置的测试。'''

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from stsd.bootstrap import bootstrap
from stsd.config import ExecutionSettings


class ExecutionRuntimeTest(unittest.TestCase):
    def test_default_runtime_is_local(self) -> None:
        with patch.dict(os.environ, {'STSD_RUNTIME': 'local'}):
            self.assertEqual(ExecutionSettings().runtime, 'local')

    def test_docker_settings_are_read(self) -> None:
        environment = {
            'STSD_RUNTIME': 'docker',
            'STSD_DOCKER_IMAGE': 'python',
            'STSD_DOCKER_NETWORK': 'host',
        }
        with patch.dict(os.environ, environment):
            settings = ExecutionSettings()
            self.assertEqual(settings.runtime, 'docker')
            self.assertEqual(settings.docker_image, 'python')
            self.assertEqual(settings.docker_network, 'host')

    def test_invalid_runtime_is_rejected_before_assembly(self) -> None:
        with patch.dict(os.environ, {'STSD_RUNTIME': 'podman'}), self.assertRaises(
            ValueError
        ):
            bootstrap(None)  # type: ignore[arg-type]

    def test_multi_worker_queue_runs_concurrently_and_wakes(self) -> None:
        import tempfile
        import threading
        from datetime import UTC, datetime
        from pathlib import Path

        from sqlalchemy import create_engine

        from stsd.executor.store import ExecutionStore
        from stsd.executor.worker import TaskQueueWorker
        from stsd.shared.events import TaskExecCompleted

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / 'queue.db'
            engine = create_engine(
                f'sqlite:///{db_path.as_posix()}',
                connect_args={'check_same_thread': False},
            )
            store = ExecutionStore(engine)
            store.create_schema()
            now = datetime.now(UTC)
            store.enqueue(task_id='t1', task_run_id='r1', project_id='p1', created_by='u', now=now)
            store.enqueue(task_id='t2', task_run_id='r2', project_id='p2', created_by='u', now=now)

            both_entered = threading.Barrier(2, timeout=5.0)
            seen: list[str] = []
            lock = threading.Lock()
            done = threading.Event()

            def run_task(entry):
                both_entered.wait()
                with lock:
                    seen.append(entry.task_id)
                    if len(seen) == 2:
                        done.set()
                return TaskExecCompleted(
                    task_id=entry.task_id,
                    task_run_id=entry.task_run_id,
                    results=(),
                )

            class _NoopPub:
                def publish(self, event) -> None:
                    pass

            worker = TaskQueueWorker(
                store=store,
                publisher=_NoopPub(),
                run_task=run_task,
                poll_interval=10.0,
                concurrency=2,
            )
            worker.start()
            try:
                worker.wake()
                self.assertTrue(done.wait(timeout=5.0))
            finally:
                worker.stop(timeout=5.0)
                engine.dispose()
            self.assertEqual(set(seen), {'t1', 't2'})


if __name__ == '__main__':
    unittest.main()
