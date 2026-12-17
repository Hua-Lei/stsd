'''Executor 鉴权解析生命周期与绑定注入测试。'''

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path

from stsd.config import get_engine
from stsd.executor import AuthResolveFailed, Executor, RevisionRunner
from stsd.executor.ports import ResolvedAuth
from stsd.executor.records import (
    RevisionDetail,
    TaskDetail,
    TaskItem,
)
from stsd.executor.store import ExecutionStore
from stsd.shared.events import RecordingPublisher
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)

from tests.test_executor import (
    NOW,
    FakeBindingLookup,
    FakeClock,
    FakePlatform,
    FakeSandboxFactory,
    FakeTaskReader,
    FakeTestPointReader,
)


class RecordingAuthResolver:
    def __init__(self) -> None:
        self.calls: list[tuple[object, str]] = []
        self.result = ResolvedAuth(
            env_vars={
                'STSD_AUTH_ADMIN_HEADERS': (
                    '{"Authorization": "Bearer token-123"}'
                ),
                'STSD_AUTH_ADMIN_TOKEN': 'token-123',
            },
            secret_values=('token-123', 'Bearer token-123'),
        )
        self.failure: Exception | None = None

    def resolve(self, environment, *, run_id: str) -> ResolvedAuth:
        self.calls.append((environment, run_id))
        if self.failure is not None:
            raise self.failure
        return self.result


class RecordingHookCaller:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def invoke(
        self,
        hook,
        *,
        run_id: str,
        test_prefix: str,
        task_id: str,
    ) -> None:
        self.calls.append(
            {
                'hook': hook,
                'run_id': run_id,
                'test_prefix': test_prefix,
                'task_id': task_id,
            }
        )


class ExecutorAuthTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "exec-auth.db"}'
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
        self.hook_caller = RecordingHookCaller()
        self.auth_resolver = RecordingAuthResolver()
        self.executor = Executor(
            store=self.store,
            task_reader=self.task_reader,
            testpoint_reader=self.testpoint_reader,
            binding_lookup=self.binding_lookup,
            runner=RevisionRunner(
                self.sandbox_factory,
                self.platform,
                revision_timeout=5,
            ),
            publisher=self.publisher,
            hook_caller=self.hook_caller,
            auth_resolver=self.auth_resolver,
            clock=self.clock,
            worker_id='worker-1',
            lease_seconds=10,
        )

    def tearDown(self) -> None:
        self._engine.dispose()
        self._tmp.cleanup()

    def configure_environment(
        self,
        *,
        auth_profiles: dict | None = None,
        hooks: dict | None = None,
    ) -> None:
        self.binding_lookup.configs['project-1'] = {
            'default_env_id': 'default',
            'environments': [
                {
                    'id': 'default',
                    'name': '默认环境',
                    'base_url': 'http://example.test',
                    'variables': {},
                    'hooks': hooks or {},
                    'allow_trial': True,
                    'auth_profiles': auth_profiles
                    or {
                        'admin': {
                            'kind': 'bearer',
                            'token': 'token-123',
                        }
                    },
                }
            ],
        }

    def make_revision(
        self,
        testpoint_id: str,
        revision_ver: int = 1,
        *,
        inputs: tuple[str, ...] = ('base_url',),
    ) -> tuple[PytestImplementation, dict[str, str]]:
        main_file = f'tests/test_{testpoint_id}_{revision_ver}.py'
        files = {
            main_file: (
                f'def test_{testpoint_id}_{revision_ver}():\n'
                '    assert True\n'
            )
        }
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version='3.14',
            main_file=main_file,
            inputs=inputs,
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
        return implementation, files

    def add_task(
        self,
        specs: Sequence[tuple[str, int]] = (('tp1', 1), ('tp2', 1)),
        *,
        config_snapshot: Mapping[str, object] | None = None,
        inputs: tuple[str, ...] = ('base_url',),
    ) -> TaskDetail:
        items = []
        for seq, (testpoint_id, revision_ver) in enumerate(specs, 1):
            self.make_revision(testpoint_id, revision_ver, inputs=inputs)
            items.append(
                TaskItem(
                    seq=seq,
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                )
            )
        task = TaskDetail(
            task_id='task-1',
            project_id='project-1',
            project_version='v1',
            status='LOCKED',
            items=tuple(items),
            config_snapshot=config_snapshot,
        )
        self.task_reader.tasks['task-1'] = task
        return task

    def test_same_run_resolves_auth_once_and_injects_bindings(self) -> None:
        self.configure_environment()
        task = self.add_task()
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        self.assertEqual(len(self.auth_resolver.calls), 1)
        self.assertEqual(len(self.platform.runs), 2)
        for _workspace, _main_file, bindings in self.platform.runs:
            self.assertEqual(bindings['base_url'], 'http://example.test')
            self.assertEqual(
                bindings['STSD_AUTH_ADMIN_HEADERS'],
                '{"Authorization": "Bearer token-123"}',
            )
            self.assertEqual(bindings['STSD_AUTH_ADMIN_TOKEN'], 'token-123')
        event = self.publisher.events[0]
        self.assertEqual(
            [result.status for result in event.results],
            ['passed', 'passed'],
        )
        self.assertIsNone(task.config_snapshot)
        self.assertNotIn('token-123', event.results[0].output)

    def test_auth_failure_marks_not_run_and_still_runs_after_hook(self) -> None:
        self.configure_environment(
            hooks={
                'after_run': {
                    'url': 'http://hooks.test/cleanup',
                    'method': 'DELETE',
                }
            }
        )
        self.auth_resolver.failure = AuthResolveFailed(
            'admin', 'login failed with HTTP 401'
        )
        self.add_task()
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(
            [result.status for result in event.results],
            ['not_run', 'not_run'],
        )
        for result in event.results:
            self.assertIn('auth resolve failed', result.output)
            self.assertIn('admin', result.output)
            self.assertIn('HTTP 401', result.output)
            self.assertNotIn('password', result.output)
        self.assertEqual(self.platform.runs, [])
        self.assertEqual(self.sandbox_factory.created, [])
        self.assertEqual(
            [call['hook'].url for call in self.hook_caller.calls],
            ['http://hooks.test/cleanup'],
        )
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_trial_resolves_auth_and_failure_returns_not_run(self) -> None:
        self.configure_environment()
        self.make_revision('tp1', 1)
        outcome = self.executor.exec_testcase_for_test('actor-1', 'tp1', 1)

        self.assertEqual(outcome.status, 'passed')
        self.assertEqual(len(self.auth_resolver.calls), 1)
        bindings = self.platform.runs[0][2]
        self.assertEqual(
            bindings['STSD_AUTH_ADMIN_HEADERS'],
            '{"Authorization": "Bearer token-123"}',
        )
        self.assertEqual(bindings['STSD_AUTH_ADMIN_TOKEN'], 'token-123')
        self.assertEqual(self.hook_caller.calls, [])

        self.auth_resolver.failure = AuthResolveFailed(
            'admin', 'login failed with HTTP 401'
        )
        failed = self.executor.exec_testcase_for_test('actor-1', 'tp1', 1)
        self.assertEqual(failed.status, 'not_run')
        self.assertIn('auth resolve failed', failed.output)
        self.assertEqual(len(self.auth_resolver.calls), 2)
        self.assertEqual(len(self.platform.runs), 1)

    def test_explicit_binding_validation_is_not_bypassed_by_auth_vars(
        self,
    ) -> None:
        self.configure_environment()
        self.add_task(specs=(('tp1', 1),), inputs=('base_url', 'missing_var'))
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(event.results[0].status, 'not_run')
        self.assertIn('missing_var', event.results[0].output)
        self.assertEqual(self.platform.runs, [])
        self.assertEqual(len(self.auth_resolver.calls), 1)

    def test_resolve_task_config_handles_corrupted_snapshot(self) -> None:
        self.configure_environment()
        task = TaskDetail(
            task_id='task-1',
            project_id='project-1',
            project_version='v1',
            status='LOCKED',
            items=(TaskItem(seq=1, testpoint_id='tp1', revision_ver=1),),
            config_snapshot={
                'id': 'default',
                'hooks': {'before_run': {'url': 'not-a-url'}},
            },
        )
        environment, env_name, target_version = (
            self.executor._resolve_task_config(task)
        )
        self.assertIsNotNone(environment)
        assert environment is not None
        self.assertEqual(environment.id, 'default')
        self.assertEqual(env_name, '默认环境')
        self.assertEqual(target_version, '')

        self.binding_lookup.configs['project-1'] = {
            'default_env_id': 'default',
            'environments': [
                {
                    'id': 'default',
                    'hooks': {
                        'before_run': {'url': 'not-a-url'}
                    },
                }
            ],
        }
        environment, env_name, target_version = (
            self.executor._resolve_task_config(task)
        )
        self.assertIsNone(environment)
        self.assertEqual(env_name, '')
        self.assertEqual(target_version, '')

    def test_corrupted_snapshot_falls_back_to_live_config_on_run(self) -> None:
        self.configure_environment()
        self.add_task(
            specs=(('tp1', 1),),
            config_snapshot={
                'id': 'default',
                'variables': 'not-a-mapping',
            },
        )
        self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        event = self.publisher.events[0]
        self.assertEqual(event.results[0].status, 'passed')
        self.assertEqual(event.target_base_url, 'http://example.test')


if __name__ == '__main__':
    unittest.main()
