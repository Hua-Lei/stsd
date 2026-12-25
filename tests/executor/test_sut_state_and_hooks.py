'''运行隔离标识与任务级复位/清理钩子的测试。'''

from __future__ import annotations

import json
import re
import tempfile
import threading
import time
import unittest
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from stsd.config import get_engine
from stsd.executor import (
    ExecutionStore,
    Executor,
    HookFailed,
    HookSpec,
    RevisionRunner,
)
from stsd.executor.adapters.hooks import HttpHookCaller
from stsd.executor.adapters.platform.pytest import PytestPlatform
from stsd.executor.ports import Sandbox
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
    RevisionDetail,
    TaskDetail,
    TaskItem,
)
from stsd.shared.events import RecordingPublisher, TaskExecCompleted
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PREFIX_RE = re.compile(r'^stsd_[a-z0-9]{1,8}$')


def expected_prefix(run_id: str) -> str:
    return 'stsd_' + re.sub(r'[^a-zA-Z0-9]', '', run_id).lower()[:8]


class FakeClock:
    def __call__(self) -> datetime:
        return NOW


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
    def __init__(
        self,
        name: str,
        events: list[tuple[str, str]],
        exit_code: int,
        stdout: str,
    ) -> None:
        self.name = name
        self.events = events
        self.exit_code = exit_code
        self.stdout = stdout
        self.files: dict[str, str] = {}
        self.runs: list[dict[str, object]] = []

    def write_file(self, path: str, content: str) -> None:
        self.files[path] = content

    def read_file(self, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        self.runs.append(
            {'argv': list(argv), 'env': dict(env or {}), 'timeout': timeout}
        )
        self.events.append(('revision', self.name))
        return CommandResult(
            exit_code=self.exit_code, stdout=self.stdout, stderr=''
        )

    def cleanup(self) -> None:
        return None


class FakeSandbox:
    def __init__(
        self,
        signature: EnvironmentSignature,
        events: list[tuple[str, str]],
        exit_code: int,
        stdout: str,
    ) -> None:
        self.signature = signature
        self.events = events
        self.exit_code = exit_code
        self.stdout = stdout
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
        workspace = FakeWorkspace(
            name, self.events, self.exit_code, self.stdout
        )
        self.workspaces.append(workspace)
        return workspace

    @contextmanager
    def workspace(self, name: str) -> Iterator[FakeWorkspace]:
        yield self.new_workspace(name)

    @property
    def is_healthy(self) -> bool:
        return not self.closed

    def close(self) -> None:
        self.closed = True


class FakeSandboxFactory:
    def __init__(self, events: list[tuple[str, str]]) -> None:
        self.events = events
        self.exit_code = 0
        self.stdout = '1 passed'
        self.created: list[FakeSandbox] = []

    def create(self, environment: EnvironmentSignature) -> Sandbox:
        sandbox = FakeSandbox(
            environment, self.events, self.exit_code, self.stdout
        )
        self.created.append(sandbox)
        return sandbox


class RecordingHookCaller:
    def __init__(self, events: list[tuple[str, str]]) -> None:
        self.events = events
        self.calls: list[dict[str, object]] = []
        self.fail_urls: set[str] = set()

    def invoke(
        self,
        hook: HookSpec,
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
        self.events.append(('hook', hook.url))
        if hook.url in self.fail_urls:
            raise HookFailed(f'{hook.url} exploded')


class ExecutorStateTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "exec.db"}'
        )
        self.store = ExecutionStore(self._engine)
        self.store.create_schema()

        self.events: list[tuple[str, str]] = []
        self.publisher = RecordingPublisher()
        self.task_reader = FakeTaskReader()
        self.testpoint_reader = FakeTestPointReader()
        self.binding_lookup = FakeBindingLookup()
        self.hook_caller = RecordingHookCaller(self.events)
        self.sandbox_factory = FakeSandboxFactory(self.events)
        self.runner = RevisionRunner(
            self.sandbox_factory,
            PytestPlatform(python='python'),
            revision_timeout=5,
            batch_size=1,
        )
        self.executor = Executor(
            store=self.store,
            task_reader=self.task_reader,
            testpoint_reader=self.testpoint_reader,
            binding_lookup=self.binding_lookup,
            runner=self.runner,
            publisher=self.publisher,
            hook_caller=self.hook_caller,
            clock=FakeClock(),
            worker_id='worker-1',
            lease_seconds=10,
        )

    def tearDown(self) -> None:
        self._engine.dispose()
        self._tmp.cleanup()

    # ------------------------------------------------------------------ 构造
    def add_revision(
        self,
        testpoint_id: str,
        revision_ver: int = 1,
        *,
        status: str = 'frozen',
        inputs: tuple[str, ...] = ('base_url',),
    ) -> None:
        main_file = f'tests/test_{testpoint_id}_{revision_ver}.py'
        files = {main_file: 'def test_ok():\n    assert True\n'}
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
                status=status,
                implementation=implementation,
            )
        )
        self.testpoint_reader.files[(testpoint_id, revision_ver)] = files

    def add_task(
        self, specs: Sequence[tuple[str, int]] = (('tp1', 1),)
    ) -> TaskDetail:
        items = []
        for seq, (testpoint_id, revision_ver) in enumerate(specs, 1):
            self.add_revision(testpoint_id, revision_ver)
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
        )
        self.task_reader.tasks['task-1'] = task
        return task

    def use_hooks(
        self,
        *,
        before: Mapping[str, object] | None = None,
        after: Mapping[str, object] | None = None,
    ) -> None:
        config = dict(self.binding_lookup.configs['project-1'])
        hooks: dict[str, object] = {}
        if before is not None:
            hooks['before_run'] = before
        if after is not None:
            hooks['after_run'] = after
        environments = [dict(env) for env in config['environments']]  # type: ignore[union-attr]
        environments[0]['hooks'] = hooks
        config['environments'] = environments
        self.binding_lookup.configs['project-1'] = config

    def environments(self) -> list[dict[str, str]]:
        return [
            run['env']
            for sandbox in self.sandbox_factory.created
            for workspace in sandbox.workspaces
            for run in workspace.runs
        ]

    def completion(self) -> TaskExecCompleted:
        self.assertEqual(len(self.publisher.events), 1)
        event = self.publisher.events[0]
        assert isinstance(event, TaskExecCompleted)
        return event

    # ------------------------------------------------------------------ 注入
    def test_task_injects_shared_run_id_and_prefix(self) -> None:
        self.add_task([('tp1', 1), ('tp2', 1)])
        entry = self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        envs = self.environments()
        self.assertEqual(len(envs), 2)
        self.assertEqual(
            {env['STSD_RUN_ID'] for env in envs}, {entry.task_run_id}
        )
        expected = expected_prefix(entry.task_run_id)
        for env in envs:
            self.assertEqual(env['STSD_TEST_PREFIX'], expected)
            self.assertRegex(env['STSD_TEST_PREFIX'], PREFIX_RE)
            self.assertEqual(env['STSD_BASE_URL'], 'http://example.test')
        self.assertEqual(self.completion().task_run_id, entry.task_run_id)

    def test_web_config_cannot_override_builtin_bindings(self) -> None:
        self.add_task([('tp1', 1)])
        self.add_revision(
            'tp1', 1, inputs=('base_url', 'run_id', 'test_prefix')
        )
        config = dict(self.binding_lookup.configs['project-1'])
        environments = [dict(env) for env in config['environments']]  # type: ignore[union-attr]
        environments[0]['variables'] = {
            'run_id': 'manual-run',
            'test_prefix': 'manual-prefix',
        }
        config['environments'] = environments
        self.binding_lookup.configs['project-1'] = config

        entry = self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        env = self.environments()[0]
        self.assertEqual(env['STSD_RUN_ID'], entry.task_run_id)
        self.assertEqual(
            env['STSD_TEST_PREFIX'], expected_prefix(entry.task_run_id)
        )
        self.assertNotEqual(env['STSD_RUN_ID'], 'manual-run')
        self.assertNotEqual(env['STSD_TEST_PREFIX'], 'manual-prefix')

    def test_trial_run_injects_fresh_run_id_and_prefix(self) -> None:
        self.add_revision('tp1', 1, status='draft')

        first = self.executor.exec_testcase_for_test('actor-1', 'tp1', 1)
        second = self.executor.exec_testcase_for_test('actor-1', 'tp1', 1)

        self.assertEqual(first.status, 'passed')
        self.assertEqual(second.status, 'passed')
        envs = self.environments()
        self.assertEqual(len(envs), 2)
        run_ids = [env['STSD_RUN_ID'] for env in envs]
        self.assertTrue(all(run_id.startswith('trial-') for run_id in run_ids))
        self.assertEqual(len(set(run_ids)), 2)
        for env in envs:
            self.assertRegex(env['STSD_TEST_PREFIX'], PREFIX_RE)
            self.assertEqual(
                env['STSD_TEST_PREFIX'], expected_prefix(env['STSD_RUN_ID'])
            )

    # ------------------------------------------------------------------ 钩子
    def test_hooks_run_in_order_with_run_context(self) -> None:
        self.use_hooks(
            before={
                'url': 'http://hooks.test/reset',
                'method': 'post',
                'headers': {'X-Test-Secret': 's3cret'},
                'timeout': 3,
            },
            after={
                'url': 'http://hooks.test/cleanup',
                'method': 'DELETE',
            },
        )
        self.add_task([('tp1', 1)])
        entry = self.executor.exec_task('actor-1', 'task-1')

        self.assertTrue(self.executor.run_once())

        before, after = self.hook_caller.calls
        self.assertEqual(
            before['hook'],
            HookSpec(
                url='http://hooks.test/reset',
                method='POST',
                headers={'X-Test-Secret': 's3cret'},
                timeout=3.0,
            ),
        )
        self.assertEqual(
            after['hook'],
            HookSpec(url='http://hooks.test/cleanup', method='DELETE'),
        )
        expected = expected_prefix(entry.task_run_id)
        for call in (before, after):
            self.assertEqual(call['run_id'], entry.task_run_id)
            self.assertEqual(call['test_prefix'], expected)
            self.assertEqual(call['task_id'], 'task-1')
        self.assertEqual(
            self.events,
            [
                ('hook', 'http://hooks.test/reset'),
                ('revision', 'tp1-1'),
                ('hook', 'http://hooks.test/cleanup'),
            ],
        )

    def test_before_run_failure_skips_revisions_and_after_run(self) -> None:
        self.use_hooks(
            before={'url': 'http://hooks.test/reset'},
            after={'url': 'http://hooks.test/cleanup'},
        )
        self.hook_caller.fail_urls.add('http://hooks.test/reset')
        self.add_task([('tp1', 1), ('tp2', 1)])

        self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        event = self.completion()
        self.assertEqual(
            [(result.testpoint_id, result.status) for result in event.results],
            [('tp1', 'not_run'), ('tp2', 'not_run')],
        )
        for result in event.results:
            self.assertIn('before_run hook failed', result.output)
            self.assertIn('exploded', result.output)
        self.assertEqual(
            [call['hook'].url for call in self.hook_caller.calls],
            ['http://hooks.test/reset'],
        )
        self.assertEqual(self.sandbox_factory.created, [])
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_invalid_before_run_config_marks_all_not_run(self) -> None:
        self.use_hooks(
            before={
                'url': 'http://hooks.test/reset',
                'method': 'PATCH',
            }
        )
        self.add_task([('tp1', 1)])

        self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        result = self.completion().results[0]
        self.assertEqual(result.status, 'not_run')
        self.assertNotIn('before_run hook failed', result.output)
        self.assertIn('hook method', result.output)
        self.assertIn('method', result.output)
        self.assertEqual(self.hook_caller.calls, [])
        self.assertEqual(self.sandbox_factory.created, [])

    def test_after_run_failure_keeps_revision_results(self) -> None:
        self.use_hooks(
            before={'url': 'http://hooks.test/reset'},
            after={'url': 'http://hooks.test/cleanup'},
        )
        self.hook_caller.fail_urls.add('http://hooks.test/cleanup')
        self.sandbox_factory.exit_code = 1
        self.sandbox_factory.stdout = '1 failed'
        self.add_task([('tp1', 1)])

        self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        result = self.completion().results[0]
        self.assertEqual(result.status, 'failed')
        self.assertIn('1 failed', result.output)
        self.assertEqual(len(self.hook_caller.calls), 2)
        entry = self.store.get_latest_for_task('task-1')
        assert entry is not None
        self.assertEqual(entry.status, 'done')

    def test_trial_run_does_not_invoke_hooks(self) -> None:
        self.use_hooks(
            before={'url': 'http://hooks.test/reset'},
            after={'url': 'http://hooks.test/cleanup'},
        )
        self.add_revision('tp1', 1, status='draft')

        outcome = self.executor.exec_testcase_for_test('actor-1', 'tp1', 1)

        self.assertEqual(outcome.status, 'passed')
        self.assertEqual(self.hook_caller.calls, [])

    def test_inputs_declaring_runtime_bindings_succeed_without_variables(
        self,
    ) -> None:
        self.add_task([('tp1', 1)])
        self.add_revision(
            'tp1',
            1,
            inputs=('base_url', 'run_id', 'test_prefix', 'STSD_RUN_ID'),
        )
        entry = self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        env = self.environments()[0]
        self.assertEqual(env['STSD_RUN_ID'], entry.task_run_id)
        self.assertEqual(
            env['STSD_TEST_PREFIX'], expected_prefix(entry.task_run_id)
        )

    def test_relative_hook_urls_resolve_against_base_url(self) -> None:
        self.use_hooks(
            before={'url': '/_test/reset'},
            after={'url': '/_test/cleanup', 'method': 'DELETE'},
        )
        self.add_task([('tp1', 1)])
        self.executor.exec_task('actor-1', 'task-1')
        self.assertTrue(self.executor.run_once())

        self.assertEqual(
            [call['hook'].url for call in self.hook_caller.calls],
            [
                'http://example.test/_test/reset',
                'http://example.test/_test/cleanup',
            ],
        )

    def test_multi_account_after_run_cleanup_per_role_and_isolation(
        self,
    ) -> None:
        from types import MappingProxyType
        from stsd.executor.ports import ResolvedAuth

        class MultiRoleAuthResolver:
            def resolve(self, environment, *, run_id: str) -> ResolvedAuth:
                return ResolvedAuth(
                    env_vars={
                        'STSD_AUTH_ADMIN_TOKEN': 'tok-admin',
                        'STSD_AUTH_USER_TOKEN': 'tok-user',
                        'STSD_AUTH_ROLES': 'admin,user',
                    },
                    secret_values=('tok-admin', 'tok-user'),
                    role_headers=MappingProxyType(
                        {
                            'admin': MappingProxyType(
                                {'Authorization': 'Bearer tok-admin'}
                            ),
                            'user': MappingProxyType(
                                {'Authorization': 'Bearer tok-user'}
                            ),
                        }
                    ),
                )

        class MultiRoleHookCaller:
            def __init__(self) -> None:
                self.calls: list[dict[str, object]] = []

            def invoke(
                self,
                hook: HookSpec,
                *,
                run_id: str,
                test_prefix: str,
                task_id: str,
                auth_roles: Sequence[str] = (),
            ) -> None:
                self.calls.append(
                    {
                        'url': hook.url,
                        'headers': dict(hook.headers),
                        'auth_role': hook.auth_role,
                        'auth_roles': tuple(auth_roles),
                    }
                )
                if hook.auth_role == 'admin':
                    raise HookFailed('admin cleanup failed')

        hook_caller = MultiRoleHookCaller()
        executor = Executor(
            store=self.store,
            task_reader=self.task_reader,
            testpoint_reader=self.testpoint_reader,
            binding_lookup=self.binding_lookup,
            runner=self.runner,
            publisher=self.publisher,
            hook_caller=hook_caller,
            auth_resolver=MultiRoleAuthResolver(),
            clock=FakeClock(),
            worker_id='worker-1',
            lease_seconds=10,
        )
        self.binding_lookup.configs['project-1'] = {
            'default_env_id': 'default',
            'environments': [
                {
                    'id': 'default',
                    'name': '默认环境',
                    'base_url': 'http://example.test',
                    'variables': {'STSD_AUTH_ADMIN_TOKEN': 'user-override'},
                    'hooks': {
                        'after_run': {
                            'url': '/_test/cleanup',
                            'method': 'DELETE',
                            'auth_role': '*',
                            'headers': {'X-Test-Secret': 'sec'},
                        }
                    },
                    'auth_profiles': {
                        'admin': {'kind': 'bearer', 'token': 'tok-admin'},
                        'user': {'kind': 'bearer', 'token': 'tok-user'},
                    },
                }
            ],
        }
        self.add_task([('tp1', 1)])
        executor.exec_task('actor-1', 'task-1')
        self.assertTrue(executor.run_once())

        # user-override 不能覆盖运行时注入的 STSD_AUTH_ADMIN_TOKEN
        self.assertEqual(
            self.environments()[0]['STSD_AUTH_ADMIN_TOKEN'], 'tok-admin'
        )
        # 逐角色清理：即使 admin 清理失败，user 仍然会执行
        self.assertEqual(len(hook_caller.calls), 2)
        self.assertEqual(
            [c['auth_role'] for c in hook_caller.calls], ['admin', 'user']
        )
        self.assertEqual(
            hook_caller.calls[0]['headers'],
            {'Authorization': 'Bearer tok-admin', 'X-Test-Secret': 'sec'},
        )
        self.assertEqual(
            hook_caller.calls[1]['headers'],
            {'Authorization': 'Bearer tok-user', 'X-Test-Secret': 'sec'},
        )
        self.assertEqual(
            [c['auth_roles'] for c in hook_caller.calls],
            [('admin',), ('user',)],
        )

    def test_role_scoped_after_run_skips_when_auth_failed(self) -> None:
        from stsd.executor.errors import AuthResolveFailed

        class FailingAuthResolver:
            def resolve(self, environment, *, run_id: str):
                raise AuthResolveFailed('admin', 'login failed with HTTP 401')

        executor = Executor(
            store=self.store,
            task_reader=self.task_reader,
            testpoint_reader=self.testpoint_reader,
            binding_lookup=self.binding_lookup,
            runner=self.runner,
            publisher=self.publisher,
            hook_caller=self.hook_caller,
            auth_resolver=FailingAuthResolver(),
            clock=FakeClock(),
            worker_id='worker-1',
            lease_seconds=10,
        )
        self.binding_lookup.configs['project-1'] = {
            'default_env_id': 'default',
            'environments': [
                {
                    'id': 'default',
                    'name': '默认环境',
                    'base_url': 'http://example.test',
                    'hooks': {
                        'after_run': {
                            'url': '/_test/cleanup',
                            'method': 'DELETE',
                            'auth_role': 'admin',
                        }
                    },
                    'auth_profiles': {
                        'admin': {'kind': 'bearer', 'token': 'tok-admin'},
                    },
                }
            ],
        }
        self.add_task([('tp1', 1)])
        executor.exec_task('actor-1', 'task-1')
        self.assertTrue(executor.run_once())
        self.assertEqual(self.hook_caller.calls, [])


class _HookServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False


class _HookHandler(BaseHTTPRequestHandler):
    records: ClassVar[list[dict[str, object]]] = []

    def do_GET(self) -> None:
        self._respond()

    def do_POST(self) -> None:
        self._respond()

    def do_PUT(self) -> None:
        self._respond()

    def do_DELETE(self) -> None:
        self._respond()

    def _respond(self) -> None:
        length = int(self.headers.get('Content-Length') or 0)
        raw_body = self.rfile.read(length).decode('utf-8') if length else ''
        _HookHandler.records.append(
            {
                'method': self.command,
                'path': self.path,
                'run_id': self.headers.get('X-STSD-Run-Id'),
                'test_prefix': self.headers.get('X-STSD-Test-Prefix'),
                'task_id': self.headers.get('X-STSD-Task-Id'),
                'secret': self.headers.get('X-Test-Secret'),
                'body': json.loads(raw_body) if raw_body else None,
            }
        )
        if self.path == '/slow':
            time.sleep(0.6)
        status = 500 if self.path == '/boom' else 200
        payload = b'kaboom' if status == 500 else b'{"ok": true}'
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, format: str, *args: object) -> None:
        return None


class HttpHookCallerTest(unittest.TestCase):
    def setUp(self) -> None:
        _HookHandler.records = []
        self.server = _HookServer(('127.0.0.1', 0), _HookHandler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        host, port = self.server.server_address
        self.base_url = f'http://{host}:{port}'
        self.caller = HttpHookCaller()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def invoke(self, hook: HookSpec) -> None:
        self.caller.invoke(
            hook,
            run_id='run-1',
            test_prefix='stsd_8f3a1c2d',
            task_id='task-1',
        )

    def test_invoke_sends_context_headers_and_json_body(self) -> None:
        self.invoke(
            HookSpec(
                url=f'{self.base_url}/ok',
                headers={'X-Test-Secret': 's3cret'},
            )
        )

        record = _HookHandler.records[0]
        self.assertEqual(record['method'], 'POST')
        self.assertEqual(record['path'], '/ok')
        self.assertEqual(record['run_id'], 'run-1')
        self.assertEqual(record['test_prefix'], 'stsd_8f3a1c2d')
        self.assertEqual(record['task_id'], 'task-1')
        self.assertEqual(record['secret'], 's3cret')
        self.assertEqual(
            record['body'],
            {
                'run_id': 'run-1',
                'test_prefix': 'stsd_8f3a1c2d',
                'task_id': 'task-1',
            },
        )

    def test_configured_header_is_not_overridden(self) -> None:
        self.invoke(
            HookSpec(
                url=f'{self.base_url}/ok',
                headers={'x-stsd-run-id': 'manual'},
            )
        )

        self.assertEqual(_HookHandler.records[0]['run_id'], 'manual')

    def test_get_hook_sends_no_body(self) -> None:
        self.invoke(HookSpec(url=f'{self.base_url}/ok', method='GET'))

        record = _HookHandler.records[0]
        self.assertEqual(record['method'], 'GET')
        self.assertIsNone(record['body'])

    def test_error_response_raises_hook_failed(self) -> None:
        with self.assertRaises(HookFailed) as caught:
            self.invoke(HookSpec(url=f'{self.base_url}/boom'))

        message = str(caught.exception)
        self.assertIn('500', message)
        self.assertIn('kaboom', message)

    def test_timeout_raises_hook_failed(self) -> None:
        with self.assertRaises(HookFailed):
            self.invoke(
                HookSpec(url=f'{self.base_url}/slow', timeout=0.2)
            )


if __name__ == '__main__':
    unittest.main()
