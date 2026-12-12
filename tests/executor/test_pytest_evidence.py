'''pytest 平台留证：junit 明细与 HTTP trace 的端到端测试。

真实执行 pytest 子进程和本地 HTTP Server，验证 ``--junitxml`` 解析、内置
HTTP 插件的脱敏/截断，以及缺文件或坏格式时的平滑降级。
'''

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from stsd.executor.adapters.platform.pytest import PytestPlatform
from stsd.executor.adapters.sandbox.local import LocalSandboxFactory
from stsd.executor.records import CommandResult, RevisionInput
from stsd.executor.runner import RevisionRunner
from stsd.shared.execution import CheckResult, HttpTrace
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)

REDACTED = '***REDACTED***'
BIG_BODY_SIZE = 20000

TEST_SCRIPT = '''
import os

import httpx
import pytest
import requests


def test_httpx_ok():
    response = httpx.get(
        os.environ["STSD_BASE_URL"] + "/ok",
        headers={"Authorization": "Bearer secret", "X-API-Key": "key-1"},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_requests_ok():
    response = requests.get(
        os.environ["STSD_BASE_URL"] + "/ok",
        headers={"Authorization": "Bearer secret", "X-API-Key": "key-2"},
    )
    assert response.ok


def test_big_response_is_truncated():
    response = requests.get(os.environ["STSD_BASE_URL"] + "/big")
    assert len(response.text) == 20000


def test_failure_keeps_stack():
    assert False, "expected failure"


@pytest.mark.skip(reason="not needed")
def test_skipped():
    pass
'''


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == '/ok':
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
        else:
            body = b'x' * BIG_BODY_SIZE
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
        self.send_header('Set-Cookie', 'session=secret')
        self.send_header('X-Request-Id', 'request-1')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return None


class FakeWorkspace:
    '''按需伪造证据文件：默认两个文件都不存在。'''

    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.commands: list[dict[str, object]] = []
        self.result = CommandResult(exit_code=0, stdout='', stderr='')

    def write_file(self, path: str, content: str) -> None:
        self.files[path] = content

    def read_file(self, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def run(
        self,
        argv: list[str],
        *,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        self.commands.append(
            {'argv': list(argv), 'env': dict(env or {}), 'timeout': timeout}
        )
        return self.result


class PytestEvidenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.base_url = (
            f'http://127.0.0.1:{self.server.server_address[1]}'
        )

        self._tmp = tempfile.TemporaryDirectory()
        self.sandbox_root = Path(self._tmp.name) / 'sandboxes'
        self.platform = PytestPlatform(
            python=sys.executable,
            install_requirements=False,
        )
        # 本机代理变量会让子进程里的 httpx 解析代理失败，测试期间置空。
        self._env = patch.dict(
            os.environ,
            {
                'http_proxy': '',
                'https_proxy': '',
                'all_proxy': '',
                'no_proxy': '',
                'HTTP_PROXY': '',
                'HTTPS_PROXY': '',
                'ALL_PROXY': '',
                'NO_PROXY': '',
            },
        )
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    # ------------------------------------------------------------------ 辅助
    def run_script(self, content: str, timeout: float = 120.0):
        main_file = 'tests/test_evidence.py'
        files = {main_file: content}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version='3.14',
            main_file=main_file,
        )
        runner = RevisionRunner(
            LocalSandboxFactory(self.sandbox_root),
            self.platform,
            revision_timeout=timeout,
        )
        return runner.run_one(
            RevisionInput(
                testpoint_id='tp-evidence',
                revision_ver=1,
                implementation=implementation,
                files=files,
                bindings={'base_url': self.base_url},
            )
        )

    @staticmethod
    def by_name(checks: tuple[CheckResult, ...]) -> dict[str, CheckResult]:
        return {check.name: check for check in checks}

    @staticmethod
    def lower_headers(trace: HttpTrace) -> dict[str, str]:
        return {
            key.lower(): value
            for key, value in trace.request_headers.items()
        }

    # ------------------------------------------------------------------ 明细
    def test_junit_report_parses_all_checks(self) -> None:
        outcome = self.run_script(TEST_SCRIPT)

        self.assertEqual(outcome.status, 'failed')
        checks = self.by_name(outcome.checks)
        self.assertEqual(
            set(checks),
            {
                'test_httpx_ok',
                'test_requests_ok',
                'test_big_response_is_truncated',
                'test_failure_keeps_stack',
                'test_skipped',
            },
        )
        self.assertEqual(checks['test_httpx_ok'].status, 'passed')
        self.assertEqual(checks['test_requests_ok'].status, 'passed')
        self.assertEqual(
            checks['test_big_response_is_truncated'].status, 'passed'
        )
        self.assertEqual(
            checks['test_failure_keeps_stack'].status, 'failed'
        )
        self.assertEqual(checks['test_skipped'].status, 'skipped')
        failure = checks['test_failure_keeps_stack'].message
        self.assertIn('expected failure', failure)
        self.assertIn('AssertionError', failure)
        self.assertGreaterEqual(checks['test_httpx_ok'].duration_ms, 0.0)

    # ------------------------------------------------------------------ trace
    def test_http_traces_are_bound_to_check_names(self) -> None:
        outcome = self.run_script(TEST_SCRIPT)

        traces = [
            trace
            for trace in outcome.http_traces
            if trace.url.endswith('/ok')
        ]
        self.assertEqual(len(traces), 2)
        self.assertEqual(
            {trace.check_name for trace in traces},
            {'test_httpx_ok', 'test_requests_ok'},
        )
        for trace in traces:
            self.assertEqual(trace.method, 'GET')
            self.assertEqual(trace.status_code, 200)
            self.assertEqual(trace.response_body, '{"ok": true}')
            headers = self.lower_headers(trace)
            self.assertEqual(headers['authorization'], REDACTED)
            self.assertEqual(headers['x-api-key'], REDACTED)
            self.assertNotIn('secret', trace.request_body)
            response_headers = {
                key.lower(): value
                for key, value in trace.response_headers.items()
            }
            self.assertEqual(
                response_headers.get('set-cookie'), REDACTED
            )
            self.assertEqual(
                response_headers.get('x-request-id'), 'request-1'
            )

    def test_large_response_body_is_truncated(self) -> None:
        outcome = self.run_script(TEST_SCRIPT)

        trace = next(
            trace
            for trace in outcome.http_traces
            if trace.check_name == 'test_big_response_is_truncated'
        )
        self.assertTrue(trace.response_body.endswith('...[truncated]'))
        self.assertEqual(
            len(trace.response_body), 8192 + len('...[truncated]')
        )

    def test_traces_are_kept_per_revision(self) -> None:
        first = self.run_script(TEST_SCRIPT)
        second = self.run_script(TEST_SCRIPT)
        self.assertEqual(
            len(first.http_traces), len(second.http_traces)
        )
        self.assertEqual(len(first.http_traces), 3)

    # ------------------------------------------------------------------ 降级
    def test_syntax_error_degrades_to_error_output(self) -> None:
        outcome = self.run_script('def test_broken(:\n    pass\n')
        self.assertEqual(outcome.status, 'error')
        self.assertIn('SyntaxError', outcome.output)
        self.assertTrue(
            all(check.status == 'error' for check in outcome.checks)
        )

    def test_missing_evidence_files_degrade_to_empty(self) -> None:
        workspace = FakeWorkspace()
        main_file = 'tests/test_demo.py'
        files = {main_file: 'def test_ok():\n    assert True\n'}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version='3.14',
            main_file=main_file,
        )
        result = self.platform.run(
            workspace, implementation, files, {'base_url': 'x'}, 30.0
        )
        self.assertEqual(result.checks, ())
        self.assertEqual(result.http_traces, ())
        self.assertIn('_stsd_http_traces.py', workspace.files)

    def test_invalid_evidence_content_degrades_to_empty(self) -> None:
        workspace = FakeWorkspace()
        workspace.files['_stsd_junit.xml'] = '<not-xml'
        workspace.files['_stsd_traces.json'] = '{"not": "a list"}'
        main_file = 'tests/test_demo.py'
        files = {main_file: 'def test_ok():\n    assert True\n'}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version='3.14',
            main_file=main_file,
        )
        result = self.platform.run(
            workspace, implementation, files, {}, 30.0
        )
        self.assertEqual(result.checks, ())
        self.assertEqual(result.http_traces, ())


if __name__ == '__main__':
    unittest.main()
