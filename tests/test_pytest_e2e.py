'''真实 pytest + 本地沙箱的端到端测试。'''

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from stsd.executor.adapters.platform.pytest import PytestPlatform
from stsd.executor.adapters.sandbox.local import LocalSandboxFactory
from stsd.executor.records import RevisionInput
from stsd.executor.runner import RevisionRunner
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps({'ok': True}).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return None


class PytestEndToEndTest(unittest.TestCase):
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
        self.factory = LocalSandboxFactory(self.sandbox_root)
        self.platform = PytestPlatform(
            python=sys.executable,
            install_pytest=False,
            install_requirements=False,
        )

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def run_implementation(
        self, content: str, timeout: float = 30.0
    ):
        main_file = 'tests/test_live.py'
        files = {main_file: content}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version=(
                f'{sys.version_info.major}.{sys.version_info.minor}'
            ),
            main_file=main_file,
            inputs=('base_url',),
        )
        runner = RevisionRunner(
            self.factory, self.platform, revision_timeout=timeout
        )
        return runner.run_one(
            RevisionInput(
                testpoint_id='tp-live',
                revision_ver=1,
                implementation=implementation,
                files=files,
                bindings={'base_url': self.base_url},
            )
        )

    def test_real_pytest_uses_base_url_binding(self) -> None:
        outcome = self.run_implementation(
            'import json\n'
            'import os\n'
            'import urllib.request\n'
            '\n'
            'def test_base_url_binding():\n'
            '    base_url = os.environ["STSD_BASE_URL"]\n'
            '    with urllib.request.urlopen(base_url + "/health") as response:\n'
            '        assert response.status == 200\n'
            '        assert json.loads(response.read())["ok"] is True\n'
        )
        self.assertEqual(outcome.status, 'passed')
        self.assertIn('1 passed', outcome.output)
        self.assertEqual(len(outcome.checks), 1)
        self.assertEqual(outcome.checks[0].name, 'test_base_url_binding')
        self.assertEqual(outcome.checks[0].status, 'passed')

    def test_real_pytest_reports_failure(self) -> None:
        outcome = self.run_implementation(
            'def test_always_fails():\n'
            '    assert False, "expected failure"\n'
        )
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('expected failure', outcome.output)
        failure = next(
            check
            for check in outcome.checks
            if check.name == 'test_always_fails'
        )
        self.assertEqual(failure.status, 'failed')
        self.assertIn('expected failure', failure.message)

    def test_real_pytest_collection_error_is_error(self) -> None:
        outcome = self.run_implementation(
            'raise RuntimeError("cannot import")\n'
        )
        self.assertEqual(outcome.status, 'error')
        self.assertIn('cannot import', outcome.output)

    def test_real_pytest_timeout_is_error(self) -> None:
        started = time.perf_counter()
        outcome = self.run_implementation(
            'import time\n'
            '\n'
            'def test_slow():\n'
            '    time.sleep(30)\n',
            timeout=1.0,
        )
        elapsed = time.perf_counter() - started
        self.assertEqual(outcome.status, 'error')
        self.assertIn('timed out', outcome.output)
        self.assertLess(elapsed, 10)


if __name__ == '__main__':
    unittest.main()
