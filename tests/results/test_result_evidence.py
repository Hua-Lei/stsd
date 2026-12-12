'''结果系统的轻量读接口与独立证据表测试。'''

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import inspect, text
from stsd.config import get_engine, get_session_factory
from stsd.shared.events import TaskExecCompleted
from stsd.shared.execution import (
    CheckResult,
    HttpTrace,
    RevisionResult,
)
from stsd.task.results import (
    GetRevisionTraces,
    GetRun,
    ListRuns,
    RecordTaskResults,
    ResultRecordingSubscriber,
    RunNotFound,
    build_results_app,
)
from stsd.task.results.adapters import orm as results_orm

REDACTED = '***REDACTED***'


def make_trace(check_name: str, path: str) -> HttpTrace:
    return HttpTrace(
        check_name=check_name,
        method='GET',
        url=f'http://example.test{path}',
        request_headers={
            'Authorization': REDACTED,
            'X-API-Key': REDACTED,
            'Accept': 'application/json',
        },
        request_body='',
        status_code=200,
        response_headers={'Content-Type': 'application/json'},
        response_body='{"ok": true}',
        duration_ms=3.5,
    )


EVENT = TaskExecCompleted(
    task_id='task-1',
    task_run_id='run-1',
    target_base_url='http://example.test',
    results=(
        RevisionResult(
            testpoint_id='tp-1',
            revision_ver=1,
            status='failed',
            output='AssertionError: boom',
            duration_ms=12.0,
            checks=(
                CheckResult(
                    name='test_ok', status='passed', duration_ms=1.0
                ),
                CheckResult(
                    name='test_bad',
                    status='failed',
                    duration_ms=2.5,
                    message='AssertionError: boom',
                ),
            ),
            http_traces=(
                make_trace('test_ok', '/ok'),
                make_trace('test_bad', '/bad'),
            ),
        ),
        RevisionResult(
            testpoint_id='tp-2',
            revision_ver=1,
            status='passed',
            output='1 passed',
            duration_ms=4.0,
        ),
    ),
)


class ResultEvidenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "results.db"}'
        )
        results_orm.start_mappers()
        results_orm.metadata.create_all(self.engine)
        self.results = build_results_app(
            get_session_factory(self.engine)
        )
        ResultRecordingSubscriber(self.results).handle(EVENT)

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def record(self, event: TaskExecCompleted) -> None:
        ResultRecordingSubscriber(self.results).handle(event)

    # ------------------------------------------------------------------ 轻量
    def test_run_returns_target_snapshot_and_light_results(self) -> None:
        run = self.results.get_run(GetRun(run_id='run-1'))
        self.assertEqual(run.target_base_url, 'http://example.test')
        self.assertEqual(run.task_id, 'task-1')
        self.assertEqual(len(run.results), 2)

        first, second = run.results
        self.assertEqual(first.testpoint_id, 'tp-1')
        self.assertEqual(first.checks, EVENT.results[0].checks)
        self.assertEqual(first.trace_count, 2)
        self.assertFalse(hasattr(first, 'http_traces'))
        self.assertEqual(second.trace_count, 0)
        self.assertEqual(second.checks, ())

    def test_list_runs_is_light_and_keeps_target_snapshot(self) -> None:
        runs = self.results.list_runs(ListRuns())
        self.assertEqual(len(runs), 1)
        summary = runs[0]
        self.assertEqual(summary.target_base_url, 'http://example.test')
        self.assertEqual(summary.counts['total'], 2)
        self.assertFalse(hasattr(summary, 'results'))

    # ------------------------------------------------------------------ 证据
    def test_revision_traces_are_read_on_demand(self) -> None:
        traces = self.results.get_revision_traces(
            GetRevisionTraces(
                run_id='run-1', testpoint_id='tp-1', revision_ver=1
            )
        )
        self.assertEqual(tuple(traces), EVENT.results[0].http_traces)
        self.assertEqual(
            {trace.request_headers['Authorization'] for trace in traces},
            {REDACTED},
        )
        self.assertEqual(
            {trace.request_headers['X-API-Key'] for trace in traces},
            {REDACTED},
        )

    def test_missing_evidence_returns_empty_list(self) -> None:
        traces = self.results.get_revision_traces(
            GetRevisionTraces(
                run_id='run-1', testpoint_id='tp-2', revision_ver=1
            )
        )
        self.assertEqual(traces, [])

    def test_unknown_run_raises_not_found(self) -> None:
        with self.assertRaises(RunNotFound):
            self.results.get_revision_traces(
                GetRevisionTraces(
                    run_id='missing', testpoint_id='tp-1', revision_ver=1
                )
            )

    # ------------------------------------------------------------------ 幂等
    def test_recording_same_event_is_idempotent(self) -> None:
        self.record(EVENT)
        runs = self.results.list_runs(ListRuns())
        self.assertEqual(len(runs), 1)
        traces = self.results.get_revision_traces(
            GetRevisionTraces(
                run_id='run-1', testpoint_id='tp-1', revision_ver=1
            )
        )
        self.assertEqual(len(traces), 2)

    # ------------------------------------------------------------------ 表
    def test_evidence_lives_in_its_own_table(self) -> None:
        tables = set(inspect(self.engine).get_table_names())
        self.assertIn('runs', tables)
        self.assertIn('run_results', tables)
        self.assertIn('run_result_evidence', tables)

    def test_record_command_accepts_target_snapshot(self) -> None:
        view = self.results.record_task_results(
            RecordTaskResults(
                task_id='task-2',
                run_id='run-2',
                results=(
                    RevisionResult(
                        testpoint_id='tp-9',
                        revision_ver=2,
                        status='passed',
                        output='ok',
                    ),
                ),
                target_base_url='http://other.test',
            )
        )
        self.assertEqual(view.run_id, 'run-2')
        self.assertEqual(view.target_base_url, 'http://other.test')


class ResultSchemaUpgradeTest(unittest.TestCase):
    """旧库的 runs / run_results 缺列时，启动升级要补列且保留旧数据。"""

    OLD_SCHEMA = (
        (
            'CREATE TABLE runs ('
            'run_id VARCHAR PRIMARY KEY, '
            'task_id VARCHAR NOT NULL, '
            'task_name VARCHAR NOT NULL, '
            'project_version VARCHAR NOT NULL, '
            'received_at DATETIME NOT NULL)'
        ),
        (
            'CREATE TABLE run_results ('
            'run_id VARCHAR NOT NULL '
            'REFERENCES runs(run_id) ON DELETE CASCADE, '
            'position INTEGER NOT NULL, '
            'testpoint_id VARCHAR NOT NULL, '
            'revision_ver INTEGER NOT NULL, '
            'testpoint_name VARCHAR NOT NULL, '
            'status VARCHAR NOT NULL, '
            'output TEXT NOT NULL, '
            'duration_ms FLOAT NOT NULL, '
            'PRIMARY KEY (run_id, testpoint_id, revision_ver))'
        ),
    )

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "legacy.db"}'
        )
        with self.engine.begin() as connection:
            for statement in self.OLD_SCHEMA:
                connection.execute(text(statement))
            connection.execute(
                text(
                    "INSERT INTO runs VALUES "
                    "('run-old', 'task-1', '任务', 'v1', '2026-01-01')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO run_results VALUES "
                    "('run-old', 0, 'tp-1', 1, '用例', 'passed', 'ok', 1.5)"
                )
            )
        results_orm.metadata.create_all(self.engine)
        results_orm.start_mappers()
        results_orm.upgrade_schema(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def test_missing_columns_are_added(self) -> None:
        inspector = inspect(self.engine)
        run_columns = {
            column['name'] for column in inspector.get_columns('runs')
        }
        result_columns = {
            column['name']
            for column in inspector.get_columns('run_results')
        }
        self.assertIn('target_base_url', run_columns)
        self.assertIn('checks_json', result_columns)
        self.assertIn('trace_count', result_columns)
        self.assertIn(
            'run_result_evidence', set(inspector.get_table_names())
        )

    def test_old_rows_get_defaults_and_stay_readable(self) -> None:
        with self.engine.connect() as connection:
            run = connection.execute(
                text(
                    'SELECT target_base_url FROM runs '
                    "WHERE run_id = 'run-old'"
                )
            ).one()
            result = connection.execute(
                text(
                    'SELECT checks_json, trace_count FROM run_results '
                    "WHERE run_id = 'run-old'"
                )
            ).one()
        self.assertEqual(run.target_base_url, '')
        self.assertEqual(result.checks_json, '[]')
        self.assertEqual(result.trace_count, 0)

    def test_upgrade_is_idempotent(self) -> None:
        results_orm.upgrade_schema(self.engine)
        results = build_results_app(get_session_factory(self.engine))
        runs = results.list_runs(ListRuns())
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].target_base_url, '')
        view = results.get_run(GetRun(run_id='run-old'))
        self.assertEqual(view.results[0].checks, ())
        self.assertEqual(view.results[0].trace_count, 0)


if __name__ == '__main__':
    unittest.main()
