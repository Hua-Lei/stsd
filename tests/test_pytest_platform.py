'''pytest 平台适配器的单元测试。'''

from __future__ import annotations

import json
import sys
import unittest
from collections.abc import Mapping, Sequence

from stsd.executor.adapters.platform.pytest import PytestPlatform
from stsd.executor.errors import (
    EnvironmentBuildFailed,
    ExecutionTimeout,
)
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
)
from stsd.shared.execution import CheckResult, HttpTrace
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)

JUNIT = (
    '<testsuites><testsuite name="pytest" tests="4">'
    '<testcase classname="tests.test_demo" name="test_ok" time="0.01" />'
    '<testcase classname="tests.test_demo" name="test_bad" time="0.02">'
    '<failure message="AssertionError: boom">'
    'assert False\nE   AssertionError: boom'
    '</failure></testcase>'
    '<testcase classname="tests.test_demo" name="test_skip" time="0.0">'
    '<skipped message="skip" /></testcase>'
    '<testcase classname="tests.test_demo" name="test_err" time="0.03">'
    '<error message="RuntimeError: broken">'
    'RuntimeError: broken'
    '</error></testcase>'
    '</testsuite></testsuites>'
)


def make_implementation(
    *,
    pip: tuple[str, ...] = (),
    python_version: str = '3.14',
    main_file: str = 'tests/test_demo.py',
) -> PytestImplementation:
    files = {main_file: 'def test_ok():\n    assert True\n'}
    return PytestImplementation(
        source=package_from_files(files),
        python_version=python_version,
        main_file=main_file,
        inputs=('base_url',),
        pip=pip,
    )


class FakeSandbox:
    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.runs: list[tuple[list[str], float | None]] = []
        self.result = CommandResult(exit_code=0, stdout='', stderr='')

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
        self.runs.append((list(argv), timeout))
        return self.result


class FakeWorkspace:
    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.runs: list[dict[str, object]] = []
        self.result = CommandResult(exit_code=0, stdout='', stderr='')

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
        return self.result

    def cleanup(self) -> None:
        return None


class PytestPlatformTest(unittest.TestCase):
    def setUp(self) -> None:
        self.platform = PytestPlatform(python=sys.executable)

    def test_environment_signature_is_platform_declaration(self) -> None:
        implementation = make_implementation(
            pip=('requests==2.0',), python_version='3.13'
        )
        signature = self.platform.environment_signature(implementation)
        self.assertEqual(
            signature,
            EnvironmentSignature(
                kind='pytest',
                runtime_version='3.13',
                dependencies=('requests==2.0',),
            ),
        )
        self.assertFalse(hasattr(signature, 'sandbox_image'))

    def test_prepare_without_requirements_does_nothing(self) -> None:
        sandbox = FakeSandbox()
        self.platform.prepare(sandbox, make_implementation())
        self.assertEqual(sandbox.runs, [])
        self.assertEqual(sandbox.files, {})

    def test_prepare_installs_requirements(self) -> None:
        sandbox = FakeSandbox()
        self.platform.prepare(
            sandbox,
            make_implementation(pip=('requests==2.0',)),
        )
        self.assertEqual(
            sandbox.files['requirements.txt'], 'requests==2.0\n'
        )
        self.assertEqual(len(sandbox.runs), 1)
        command, timeout = sandbox.runs[0]
        self.assertEqual(command[:4], [sys.executable, '-m', 'pip', 'install'])
        self.assertIn('-r', command)
        self.assertIn('requirements.txt', command)
        self.assertEqual(timeout, 600.0)

    def test_prepare_failure_raises(self) -> None:
        sandbox = FakeSandbox()
        sandbox.result = CommandResult(
            exit_code=1, stdout='', stderr='no network'
        )
        with self.assertRaises(EnvironmentBuildFailed):
            self.platform.prepare(
                sandbox,
                make_implementation(pip=('requests==2.0',)),
            )

    def test_prepare_installs_pytest_when_configured(self) -> None:
        platform = PytestPlatform(
            python=sys.executable, install_pytest=True
        )
        sandbox = FakeSandbox()
        platform.prepare(sandbox, make_implementation())
        command, _ = sandbox.runs[0]
        self.assertIn('pytest', command)

    def test_run_command_uses_junit_and_trace_plugin(self) -> None:
        workspace = FakeWorkspace()
        result = self.platform.run(
            workspace,
            make_implementation(),
            {'tests/test_demo.py': 'x'},
            {'base_url': 'http://example.test'},
            30.0,
        )

        self.assertEqual(result.status, 'passed')
        self.assertEqual(workspace.files['tests/test_demo.py'], 'x')
        self.assertIn('_stsd_http_traces.py', workspace.files)
        call = workspace.runs[0]
        argv = call['argv']
        self.assertIn('tests/test_demo.py', argv)
        self.assertIn('no:cacheprovider', argv)
        self.assertIn('_stsd_http_traces', argv)
        self.assertIn('--junitxml=_stsd_junit.xml', argv)
        self.assertEqual(call['env']['STSD_BASE_URL'], 'http://example.test')
        self.assertEqual(call['env']['PYTHONPATH'], '.')
        self.assertEqual(call['timeout'], 30.0)

    def test_run_parses_junit_checks(self) -> None:
        workspace = FakeWorkspace()
        workspace.files['_stsd_junit.xml'] = JUNIT
        workspace.result = CommandResult(
            exit_code=1,
            stdout='F\n1 failed, 1 passed, 1 skipped, 1 error\n',
            stderr='',
        )
        result = self.platform.run(
            workspace, make_implementation(), {}, {}, 30.0
        )
        self.assertEqual(result.status, 'failed')
        checks = {check.name: check for check in result.checks}
        self.assertEqual(
            set(checks),
            {'test_ok', 'test_bad', 'test_skip', 'test_err'},
        )
        self.assertEqual(checks['test_ok'].status, 'passed')
        self.assertEqual(checks['test_ok'].duration_ms, 10.0)
        self.assertEqual(checks['test_bad'].status, 'failed')
        self.assertIn('AssertionError: boom', checks['test_bad'].message)
        self.assertIn('assert False', checks['test_bad'].message)
        self.assertEqual(checks['test_skip'].status, 'skipped')
        self.assertEqual(checks['test_err'].status, 'error')
        self.assertIn('RuntimeError: broken', checks['test_err'].message)

    def test_run_passes_prefixed_auth_env_vars_through(self) -> None:
        workspace = FakeWorkspace()
        result = self.platform.run(
            workspace,
            make_implementation(),
            {'tests/test_demo.py': 'x'},
            {
                'base_url': 'http://example.test',
                'STSD_AUTH_ADMIN_HEADERS': (
                    '{"Authorization": "Bearer token-123"}'
                ),
                'STSD_AUTH_ADMIN_TOKEN': 'token-123',
            },
            30.0,
        )
        self.assertEqual(result.status, 'passed')
        environment = workspace.runs[0]['env']
        self.assertEqual(
            environment['STSD_BASE_URL'], 'http://example.test'
        )
        self.assertEqual(
            environment['STSD_AUTH_ADMIN_HEADERS'],
            '{"Authorization": "Bearer token-123"}',
        )
        self.assertEqual(environment['STSD_AUTH_ADMIN_TOKEN'], 'token-123')
        self.assertNotIn('STSD_STSD_AUTH_ADMIN_TOKEN', environment)

    def test_run_reads_http_traces(self) -> None:
        workspace = FakeWorkspace()
        trace = HttpTrace(
            check_name='test_ok',
            method='GET',
            url='http://example.test/ok',
            request_headers={'Authorization': '***REDACTED***'},
            request_body='',
            status_code=200,
            response_headers={'Content-Type': 'application/json'},
            response_body='{"ok": true}',
            duration_ms=1.5,
        )
        workspace.files['_stsd_traces.json'] = json.dumps(
            [trace.to_dict()]
        )
        result = self.platform.run(
            workspace, make_implementation(), {}, {}, 30.0
        )
        self.assertEqual(result.http_traces, (trace,))

    def test_run_degrades_on_broken_evidence_files(self) -> None:
        workspace = FakeWorkspace()
        workspace.files['_stsd_junit.xml'] = '<not-xml'
        workspace.files['_stsd_traces.json'] = '{"traces": []}'
        result = self.platform.run(
            workspace, make_implementation(), {}, {}, 30.0
        )
        self.assertEqual(result.checks, ())
        self.assertEqual(result.http_traces, ())

    def test_run_maps_exit_code_to_status(self) -> None:
        for exit_code, status in (
            (0, 'passed'),
            (1, 'failed'),
            (2, 'error'),
            (3, 'error'),
            (4, 'error'),
            (5, 'error'),
            (-9, 'error'),
        ):
            workspace = FakeWorkspace()
            workspace.result = CommandResult(
                exit_code=exit_code, stdout='claimed output', stderr=''
            )
            result = self.platform.run(
                workspace,
                make_implementation(),
                {},
                {},
                30.0,
            )
            self.assertEqual(result.status, status, exit_code)

    def test_run_merges_stderr_into_output(self) -> None:
        workspace = FakeWorkspace()
        workspace.result = CommandResult(
            exit_code=0, stdout='out\n', stderr='warn\n'
        )
        result = self.platform.run(
            workspace, make_implementation(), {}, {}, 30.0
        )
        self.assertEqual(result.output, 'out\nwarn')

    def test_run_keeps_output_tail(self) -> None:
        workspace = FakeWorkspace()
        workspace.result = CommandResult(
            exit_code=0, stdout='HEAD' + 'x' * 25000 + 'TAIL', stderr=''
        )
        result = self.platform.run(
            workspace, make_implementation(), {}, {}, 30.0
        )
        self.assertTrue(result.output.endswith('TAIL'))
        self.assertNotIn('HEAD', result.output)

    def test_run_timeout_raises(self) -> None:
        workspace = FakeWorkspace()
        workspace.result = CommandResult(
            exit_code=-9, stdout='', stderr='', timed_out=True
        )
        with self.assertRaises(ExecutionTimeout):
            self.platform.run(
                workspace,
                make_implementation(),
                {'tests/test_demo.py': 'x'},
                {'base_url': 'http://example.test'},
                1.0,
            )


if __name__ == '__main__':
    unittest.main()
