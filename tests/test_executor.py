'''执行器队列链路与单条试跑链路的测试。'''

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterator

from stsd.config import get_engine
from stsd.executor import (
    EnvironmentBuildFailed,
    Executor,
    ImplementationMissing,
    InvalidArgument,
    RevisionNotFound,
    RevisionRunner,
    SandboxBroken,
    TaskNotExecutable,
    TaskNotFound,
)
from stsd.executor.ports import Sandbox, Workspace
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
    PlatformResult,
    RevisionDetail,
    TaskDetail,
    TaskItem,
)
from stsd.executor.store import ExecutionStore
from stsd.shared.events import RecordingPublisher, TaskExecCompleted
from stsd.shared.execution import CheckResult, HttpTrace
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def python_version(environment: EnvironmentSignature) -> str:
    return environment.runtime_version


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeTaskReader:
    def __init__(self) -> None:
        self.tasks: dict[str, TaskDetail] = {}

    def get_task(self, task_id: str) -> TaskDetail | None:
        return self.tasks.get(task_id)


class FakeTestPointReader:
    def __init__(self) -> None:
        self.revisions: dict[tuple[str, int], RevisionDetail] = {}
        self.files: dict[tuple[str, int], dict[str, str]] = {}

    def get_revision(
        self, testpoint_id: str, revision_ver: int
    ) -> RevisionDetail | None:
        return self.revisions.get((testpoint_id, revision_ver))

    def get_files(
        self, testpoint_id: str, revision_ver: int
    ) -> Mapping[str, str] | None:
        return self.files.get((testpoint_id, revision_ver))


class FakeBindingLookup:
    def __init__(self) -> None:
        self.configs: dict[str, dict[str, object]] = {
            'project-1': {
                'default_env_id': 'default',
                'environments': [
                    {
                        'id': 'default',
                        'name': '默认环境',
                        'base_url': 'http://example.test',
                        'variables': {},
                        'hooks': {},
                        'allow_trial': True,
                    }
                ],
            }
        }

    def get_web_config(
        self, project_id: str
    ) -> Mapping[str, object] | None:
        return self.configs.get(project_id)


class FakeWorkspace:
    def __init__(self, name: str) -> None:
        self.name = name
        self.files: dict[str, str] = {}
        self.cleaned = False

    def write_file(self, path: str, content: str) -> None:
        self.files[path] = content

    def read_file(self, path: str) -> str:
        return self.files[path]

    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        return CommandResult(exit_code=0, stdout='', stderr='')

    def cleanup(self) -> None:
        self.cleaned = True


class FakeSandbox:
    def __init__(self, signature: EnvironmentSignature) -> None:
        self.signature = signature
        self.workspaces: list[FakeWorkspace] = []
        self.closed = False

    def write_file(self, path: str, content: str) -> None:
        return None

    def read_file(self, path: str) -> str:
        return ''

    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        return CommandResult(exit_code=0, stdout='', stderr='')

    def new_workspace(self, name: str) -> FakeWorkspace:
        workspace = FakeWorkspace(name)
        self.workspaces.append(workspace)
        return workspace

    @contextmanager
    def workspace(self, name: str) -> Iterator[FakeWorkspace]:
        workspace = self.new_workspace(name)
        try:
            yield workspace
        finally:
            workspace.cleanup()

    @property
    def is_healthy(self) -> bool:
        return not self.closed

    def close(self) -> None:
        self.closed = True


class FakeSandboxFactory:
    def __init__(self) -> None:
        self.created: list[FakeSandbox] = []
        self.fail_python_versions: set[str] = set()

    def create(self, environment: EnvironmentSignature) -> Sandbox:
        version = python_version(environment)
        if version in self.fail_python_versions:
            raise EnvironmentBuildFailed(
                f'cannot build python {version}'
            )
        sandbox = FakeSandbox(environment)
        self.created.append(sandbox)
        return sandbox


class FakePlatform:
    kind = 'pytest'

    def __init__(self) -> None:
        self.outcomes: dict[str, PlatformResult] = {}
        self.fail_python_versions: set[str] = set()
        self.prepared: list[EnvironmentSignature] = []
        self.runs: list[tuple[str, str, dict[str, str]]] = []

    def environment_signature(
        self, implementation: PytestImplementation
    ) -> EnvironmentSignature:
        return EnvironmentSignature(
            kind='pytest',
            runtime_version=implementation.python_version,
            dependencies=implementation.pip,
        )

    def prepare(
        self, sandbox: Sandbox, implementation: PytestImplementation
    ) -> None:
        signature = self.environment_signature(implementation)
        self.prepared.append(signature)
        version = python_version(signature)
        if version in self.fail_python_versions:
            raise EnvironmentBuildFailed(
                f'cannot prepare python {version}'
            )

    def run(
        self,
        workspace: Workspace,
        implementation: PytestImplementation,
        files: Mapping[str, str],
        bindings: Mapping[str, str],
        timeout: float,
    ) -> PlatformResult:
        main_file = implementation.main_file
        self.runs.append(
            (
                getattr(workspace, 'name', ''),
                main_file,
                dict(bindings),
            )
        )
        return self.outcomes.get(
            main_file, PlatformResult(status='passed')
        )


class ExecutorTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "exec.db"}'
        )
        self._engine = engine
        self.store = ExecutionStore(engine)
        self.store.create_schema()

        self.clock = FakeClock(NOW)
        self.publisher = RecordingPublisher()
        self.task_reader = FakeTaskReader()
        self.testpoint_reader = FakeTestPointReader()
        self.binding_lookup = FakeBindingLookup()
        self.platform = FakePlatform()
        self.sandbox_factory = FakeSandboxFactory()
        self.runner = RevisionRunner(
            self.sandbox_factory, self.platform, revision_timeout=5
        )
        self.executor = Executor(
            store=self.store,
            task_reader=self.task_reader,
            testpoint_reader=self.testpoint_reader,
            binding_lookup=self.binding_lookup,
            runner=self.runner,
            publisher=self.publisher,
            clock=self.clock,
            worker_id='worker-1',
            lease_seconds=10,
        )

    def tearDown(self) -> None:
        self._engine.dispose()
        self._tmp.cleanup()

    # ------------------------------------------------------------------ 构造
    def make_implementation(
        self,
        testpoint_id: str,
        revision_ver: int = 1,
        python_version: str = '3.14',
    ) -> tuple[Implementation, dict[str, str], str]:
        main_file = f'tests/test_{testpoint_id}_{revision_ver}.py'
        files = {
            main_file: (
                f'def test_{testpoint_id}_{revision_ver}():\n'
                '    assert True\n'
            )
        }
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version=python_version,
            main_file=main_file,
            inputs=('base_url',),
        )
        return implementation, files, main_file

    def add_task(
        self,
        specs: Sequence[tuple[str, int, str]],
        *,
        task_id: str = 'task-1',
    ) -> TaskDetail:
        items: list[TaskItem] = []
        for seq, (testpoint_id, revision_ver, python_version) in enumerate(
            specs, 1
        ):
            implementation, files, _ = self.make_implementation(
                testpoint_id, revision_ver, python_version
            )
            self.testpoint_reader.revisions[(testpoint_id, revision_ver)] = (
                RevisionDetail(
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                    project_id='project-1',
                    status='frozen',
                    implementation=implementation,
                )
            )
            self.testpoint_reader.files[(testpoint_id, revision_ver)] = files
            items.append(
                TaskItem(
                    seq=seq,
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                )
            )
        task = TaskDetail(
            task_id=task_id,
            project_id='project-1',
            project_version='v1',
            status='LOCKED',
            items=tuple(items),
        )
        self.task_reader.tasks[task_id] = task
        return task

    def main_file(self, testpoint_id: str, revision_ver: int = 1) -> str:
        return f'tests/test_{testpoint_id}_{revision_ver}.py'

    # ------------------------------------------------------------------ 入队
    def test_exec_task_requires_locked_task_and_is_idempotent(self) -> None:
        self.add_task([('tp1', 1, '3.14')])
        first = self.executor.exec_task('actor-1', 'task-1')
        self.assertEqual(first.status, 'pending')
        latest = self.store.get_latest_for_task('task-1')
        assert latest is not None
        self.assertEqual(latest.task_run_id, first.task_run_id)
        self.assertEqual(latest.status, 'pending')

        self.task_reader.tasks['draft'] = TaskDetail(
            task_id='draft',
            project_id='project-1',
            project_version='v1',
            status='DRAFT',
            items=(),
        )
        with self.assertRaises(TaskNotExecutable):
            self.executor.exec_task('actor-1', 'draft')
        with self.assertRaises(TaskNotFound):
            self.executor.exec_task('actor-1', 'missing')
        with self.assertRaises(InvalidArgument):
            self.executor.exec_task('', 'task-1')

    # ------------------------------------------------------------------ 队列
    def test_run_once_all_passed_publishes_completion(self) -> None:
        self.add_task([('tp1', 1, '3.14'), ('tp2', 1, '3.14')])
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        self.assertEqual(len(self.publisher.events), 1)
        event = self.publisher.events[0]
        self.assertIsInstance(event, TaskExecCompleted)
        self.assertEqual(event.task_id, 'task-1')
        self.assertEqual(event.target_base_url, 'http://example.test')
        self.assertEqual(
            [(item.testpoint_id, item.status) for item in event.results],
            [('tp1', 'passed'), ('tp2', 'passed')],
        )
        self.assertGreaterEqual(event.results[0].duration_ms, 0.0)
        self.assertEqual(event.results[0].checks, ())
        self.assertEqual(event.results[0].http_traces, ())
        self.assertEqual(len(self.sandbox_factory.created), 1)
        self.assertTrue(self.sandbox_factory.created[0].closed)
        self.assertTrue(
            all(
                workspace.cleaned
                for workspace in self.sandbox_factory.created[0].workspaces
            )
        )
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_event_carries_checks_traces_and_target_snapshot(self) -> None:
        self.add_task([('tp1', 1, '3.14')])
        checks = (
            CheckResult(name='test_a', status='passed', duration_ms=1.0),
            CheckResult(
                name='test_b',
                status='failed',
                duration_ms=2.0,
                message='AssertionError: boom',
            ),
        )
        traces = (
            HttpTrace(
                check_name='test_b',
                method='GET',
                url='http://example.test/b',
                request_headers={'Authorization': '***REDACTED***'},
                request_body='',
                status_code=500,
                response_headers={'Content-Type': 'application/json'},
                response_body='{"error": "boom"}',
            ),
        )
        self.platform.outcomes[self.main_file('tp1')] = PlatformResult(
            status='failed',
            output='1 failed',
            checks=checks,
            http_traces=traces,
        )
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(event.target_base_url, 'http://example.test')
        self.assertEqual(event.results[0].checks, checks)
        self.assertEqual(event.results[0].http_traces, traces)

    def test_run_once_mixed_failed_and_error(self) -> None:
        self.add_task([('tp1', 1, '3.14'), ('tp2', 1, '3.14')])
        self.platform.outcomes[self.main_file('tp1')] = PlatformResult(
            status='failed',
            output='assertion failed',
        )
        self.platform.outcomes[self.main_file('tp2')] = PlatformResult(
            status='error',
            output='collection error',
        )
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(
            [item.status for item in event.results], ['failed', 'error']
        )
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_environment_build_failure_marks_group_not_run(self) -> None:
        self.add_task([('tp1', 1, '3.14'), ('tp2', 1, '3.13')])
        self.platform.fail_python_versions.add('3.13')
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        by_id = {item.testpoint_id: item for item in event.results}
        self.assertEqual(by_id['tp1'].status, 'passed')
        self.assertEqual(by_id['tp2'].status, 'not_run')
        self.assertIn('python', by_id['tp2'].output)
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_environment_create_failure_marks_group_not_run(self) -> None:
        self.add_task([('tp1', 1, '3.14'), ('tp2', 1, '3.13')])
        self.sandbox_factory.fail_python_versions.add('3.13')
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        by_id = {item.testpoint_id: item for item in event.results}
        self.assertEqual(by_id['tp2'].status, 'not_run')
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_sorts_by_environment_and_reuses_sandbox(self) -> None:
        self.add_task(
            [
                ('tp1', 1, '3.14'),
                ('tp2', 1, '3.13'),
                ('tp3', 1, '3.14'),
            ]
        )
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        self.assertEqual(len(self.sandbox_factory.created), 2)
        self.assertEqual(
            [main for _, main, _ in self.platform.runs],
            [
                self.main_file('tp2'),
                self.main_file('tp1'),
                self.main_file('tp3'),
            ],
        )
        event = self.publisher.events[0]
        self.assertEqual(
            [item.testpoint_id for item in event.results],
            ['tp1', 'tp2', 'tp3'],
        )

    def test_lease_expiry_reclaims_and_reruns(self) -> None:
        self.add_task([('tp1', 1, '3.14')])
        self.executor.exec_task('actor-1', 'task-1')
        first = self.store.claim(
            worker_id='dead-worker', lease_seconds=1, now=self.clock.now
        )
        self.assertIsNotNone(first)
        self.clock.advance(10)

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(event.task_run_id, first.task_run_id)
        entry = self.store.get_run(first.task_run_id)
        assert entry is not None
        self.assertEqual(entry.status, 'done')
        self.assertEqual(entry.task_run_id, first.task_run_id)
        self.assertEqual(len(self.platform.runs), 1)

    def test_task_with_draft_revision_marks_error(self) -> None:
        self.add_task([('tp1', 1, '3.14')])
        self.testpoint_reader.revisions[('tp1', 1)] = replace(
            self.testpoint_reader.revisions[('tp1', 1)], status='draft'
        )
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(event.results[0].status, 'error')
        self.assertEqual(self.platform.runs, [])
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_run_once_without_work_returns_false(self) -> None:
        self.assertFalse(self.executor.run_once())

    def test_sandbox_broken_marks_revision_error_and_recreates(self) -> None:
        self.add_task([('tp1', 1, '3.14'), ('tp2', 1, '3.14')])

        original_run = self.platform.run
        broken = {'raised': False}

        def run(workspace, implementation, files, bindings, timeout):
            if not broken['raised']:
                broken['raised'] = True
                raise SandboxBroken('cannot kill process')
            return original_run(
                workspace, implementation, files, bindings, timeout
            )

        self.platform.run = run  # type: ignore[method-assign]
        self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(event.results[0].status, 'error')
        self.assertEqual(event.results[1].status, 'passed')
        self.assertEqual(len(self.sandbox_factory.created), 2)
        self.assertTrue(self.sandbox_factory.created[0].closed)

    # ------------------------------------------------------------------ 单条
    def test_exec_testcase_for_test_does_not_enqueue_or_publish(self) -> None:
        implementation, files, _ = self.make_implementation('tp1')
        self.testpoint_reader.revisions[('tp1', 1)] = RevisionDetail(
            testpoint_id='tp1',
            revision_ver=1,
            project_id='project-1',
            status='draft',
            implementation=implementation,
        )
        self.testpoint_reader.files[('tp1', 1)] = files

        outcome = self.executor.exec_testcase_for_test(
            'actor-1', 'tp1', 1
        )

        self.assertEqual(outcome.status, 'passed')
        bindings = self.platform.runs[0][2]
        self.assertEqual(bindings['base_url'], 'http://example.test')
        self.assertTrue(bindings['run_id'].startswith('trial-'))
        self.assertTrue(bindings['test_prefix'].startswith('stsd_'))
        self.assertIsNone(self.store.get_latest_for_task('tp1'))
        self.assertEqual(self.publisher.events, [])
        self.assertEqual(len(self.sandbox_factory.created), 1)
        self.assertTrue(self.sandbox_factory.created[0].closed)

    def test_exec_testcase_for_test_rejects_missing_revision(self) -> None:
        with self.assertRaises(RevisionNotFound):
            self.executor.exec_testcase_for_test('actor-1', 'missing', 1)

    def test_exec_testcase_for_test_rejects_missing_implementation(self) -> None:
        self.testpoint_reader.revisions[('tp1', 1)] = RevisionDetail(
            testpoint_id='tp1',
            revision_ver=1,
            project_id='project-1',
            status='draft',
            implementation=None,
        )
        with self.assertRaises(ImplementationMissing):
            self.executor.exec_testcase_for_test('actor-1', 'tp1', 1)

    def test_exec_testcase_for_test_missing_binding_returns_not_run(self) -> None:
        implementation, files, _ = self.make_implementation('tp1')
        self.testpoint_reader.revisions[('tp1', 1)] = RevisionDetail(
            testpoint_id='tp1',
            revision_ver=1,
            project_id='project-1',
            status='draft',
            implementation=implementation,
        )
        self.testpoint_reader.files[('tp1', 1)] = files
        self.binding_lookup.configs.pop('project-1')

        outcome = self.executor.exec_testcase_for_test(
            'actor-1', 'tp1', 1
        )

        self.assertEqual(outcome.status, 'not_run')
        self.assertIn('web_config', outcome.output)
        self.assertEqual(self.publisher.events, [])


if __name__ == '__main__':
    unittest.main()
