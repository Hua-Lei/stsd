'''Job 队列表的调度语义测试。'''

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from stsd.config import get_engine
from stsd.executor.store import ExecutionStore, exec_queue

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class ExecutionStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        db = Path(self._tmp.name) / 'queue.db'
        self.engine = get_engine(f'sqlite:///{db}')
        self.store = ExecutionStore(self.engine)
        self.store.create_schema()

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def enqueue(
        self,
        task_id: str = 'task-1',
        run_id: str = 'run-1',
        project_id: str = 'project-1',
    ):
        return self.store.enqueue(
            task_id=task_id,
            task_run_id=run_id,
            project_id=project_id,
            created_by='actor-1',
            now=NOW,
        )

    def count(self) -> int:
        with self.engine.connect() as connection:
            return connection.execute(
                select(func.count()).select_from(exec_queue)
            ).scalar_one()

    def test_enqueue_is_idempotent(self) -> None:
        first = self.enqueue()
        second = self.store.enqueue(
            task_id='task-1',
            task_run_id='run-1',
            project_id='project-1',
            created_by='actor-1',
            now=NOW,
        )
        self.assertEqual(first.task_run_id, 'run-1')
        self.assertEqual(second.task_run_id, 'run-1')
        self.assertEqual(first.status, 'pending')
        self.assertEqual(self.count(), 1)

    def test_claim_sets_lease_and_blocks_second_worker(self) -> None:
        self.enqueue()
        claimed = self.store.claim(
            worker_id='worker-1', lease_seconds=10, now=NOW
        )
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.status, 'running')
        self.assertEqual(claimed.worker_id, 'worker-1')
        self.assertEqual(claimed.lease_until, NOW + timedelta(seconds=10))
        self.assertEqual(claimed.started_at, NOW)

        self.assertIsNone(
            self.store.claim(
                worker_id='worker-2',
                lease_seconds=10,
                now=NOW + timedelta(seconds=5),
            )
        )

    def test_expired_lease_is_reclaimable(self) -> None:
        self.enqueue()
        first = self.store.claim(
            worker_id='worker-1', lease_seconds=10, now=NOW
        )
        second = self.store.claim(
            worker_id='worker-2',
            lease_seconds=10,
            now=NOW + timedelta(seconds=11),
        )
        self.assertIsNotNone(second)
        self.assertEqual(second.task_id, first.task_id)
        self.assertEqual(second.task_run_id, first.task_run_id)
        self.assertEqual(second.worker_id, 'worker-2')
        self.assertEqual(second.status, 'running')

    def test_mark_done_releases_lease_and_records_publication(self) -> None:
        self.enqueue()
        self.store.claim(worker_id='worker-1', lease_seconds=10, now=NOW)
        finished_at = NOW + timedelta(seconds=3)
        self.assertTrue(
            self.store.mark_done(
                task_run_id='run-1',
                worker_id='worker-1',
                now=finished_at,
            )
        )
        entry = self.store.get_run('run-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')
        self.assertEqual(entry.finished_at, finished_at)
        self.assertEqual(entry.published_at, finished_at)
        self.assertIsNone(entry.lease_until)
        self.assertIsNone(
            self.store.claim(
                worker_id='worker-2',
                lease_seconds=10,
                now=finished_at + timedelta(hours=1),
            )
        )

    def test_mark_failed_records_error(self) -> None:
        self.enqueue()
        self.store.claim(worker_id='worker-1', lease_seconds=10, now=NOW)
        self.assertTrue(
            self.store.mark_failed(
                task_run_id='run-1',
                worker_id='worker-1',
                error='boom',
                now=NOW + timedelta(seconds=1),
            )
        )
        entry = self.store.get_run('run-1')
        assert entry is not None
        self.assertEqual(entry.status, 'failed')
        self.assertEqual(entry.last_error, 'boom')
        self.assertIsNone(entry.lease_until)


if __name__ == '__main__':
    unittest.main()
