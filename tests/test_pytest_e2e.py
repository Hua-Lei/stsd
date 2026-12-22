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
        if self.path.startswith('/hang'):
            time.sleep(10)
        body = json.dumps({'ok': True, 'path': self.path}).encode('utf-8')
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

    def test_run_batch_isolates_traces_and_checks(self) -> None:
        py_ver = f'{sys.version_info.major}.{sys.version_info.minor}'
        inputs = []
        for idx, path in enumerate(('/a', '/b', '/c')):
            content = (
                'import os, httpx\n'
                'def test_call():\n'
                '    base = os.environ["STSD_BASE_URL"]\n'
                '    with httpx.Client(trust_env=False) as c:\n'
                f'        r = c.get(base + "{path}")\n'
                f'        assert r.status_code == 200 and r.json()["path"] == "{path}"\n'
            )
            files = {'tests/test_item.py': content}
            impl = PytestImplementation(
                source=package_from_files(files),
                python_version=py_ver,
                main_file='tests/test_item.py',
                inputs=('base_url',),
            )
            inputs.append(
                RevisionInput(
                    testpoint_id=f'tp-{idx}',
                    revision_ver=1,
                    implementation=impl,
                    files=files,
                    bindings={'base_url': self.base_url},
                )
            )
        runner = RevisionRunner(self.factory, self.platform, revision_timeout=30.0)
        outcomes = runner.run(inputs)
        self.assertEqual([o.status for o in outcomes], ['passed', 'passed', 'passed'])
        for idx, path in enumerate(('/a', '/b', '/c')):
            self.assertEqual(len(outcomes[idx].checks), 1)
            self.assertEqual(len(outcomes[idx].http_traces), 1)
            self.assertTrue(outcomes[idx].http_traces[0].url.endswith(path))

    def test_http_timeout_cap_interrupts_hanging_httpx_call(self) -> None:
        platform = PytestPlatform(
            python=sys.executable,
            install_pytest=False,
            install_requirements=False,
            http_timeout=0.8,
        )
        content = (
            'import os, httpx\n'
            'def test_hang():\n'
            '    base = os.environ["STSD_BASE_URL"]\n'
            '    with httpx.Client(trust_env=False, timeout=None) as c:\n'
            '        c.get(base + "/hang")\n'
        )
        files = {'tests/test_hang.py': content}
        impl = PytestImplementation(
            source=package_from_files(files),
            python_version=f'{sys.version_info.major}.{sys.version_info.minor}',
            main_file='tests/test_hang.py',
            inputs=('base_url',),
        )
        runner = RevisionRunner(self.factory, platform, revision_timeout=30.0)
        started = time.perf_counter()
        outcome = runner.run_one(
            RevisionInput(
                testpoint_id='tp-hang',
                revision_ver=1,
                implementation=impl,
                files=files,
                bindings={'base_url': self.base_url},
            )
        )
        elapsed = time.perf_counter() - started
        self.assertEqual(outcome.status, 'failed')
        self.assertEqual(outcome.outcome_kind, 'timeout')
        self.assertLess(elapsed, 10.0)

    def test_warm_worker_reuses_process_and_isolates_state(self) -> None:
        platform = PytestPlatform(
            python=sys.executable,
            install_pytest=False,
            install_requirements=False,
            http_timeout=4.0,
            warm_worker=True,
        )
        try:
            runner = RevisionRunner(self.factory, platform, revision_timeout=30.0)
            py_ver = f'{sys.version_info.major}.{sys.version_info.minor}'
            for idx, path in enumerate(('/warm_a', '/warm_b')):
                content = (
                    'import os, httpx\n'
                    'def test_warm():\n'
                    '    base = os.environ["STSD_BASE_URL"]\n'
                    '    tag = os.environ["STSD_TAG"]\n'
                    f'    assert tag == "tag_{idx}"\n'
                    '    with httpx.Client(trust_env=False) as c:\n'
                    f'        r = c.get(base + "{path}")\n'
                    f'        assert r.status_code == 200 and r.json()["path"] == "{path}"\n'
                )
                files = {'tests/test_warm.py': content}
                impl = PytestImplementation(
                    source=package_from_files(files),
                    python_version=py_ver,
                    main_file='tests/test_warm.py',
                    inputs=('base_url', 'tag'),
                )
                outcome = runner.run_one(
                    RevisionInput(
                        testpoint_id=f'tp-warm-{idx}',
                        revision_ver=1,
                        implementation=impl,
                        files=files,
                        bindings={'base_url': self.base_url, 'tag': f'tag_{idx}'},
                    )
                )
                self.assertEqual(outcome.status, 'passed', outcome.output)
                self.assertEqual(len(outcome.checks), 1)
                self.assertEqual(len(outcome.http_traces), 1)
                self.assertTrue(outcome.http_traces[0].url.endswith(path))
        finally:
            platform.close()

    def test_warm_worker_hang_finishes_under_six_seconds(self) -> None:
        platform = PytestPlatform(
            python=sys.executable,
            install_pytest=False,
            install_requirements=False,
            http_timeout=4.0,
            warm_worker=True,
        )
        try:
            runner = RevisionRunner(self.factory, platform, revision_timeout=30.0)
            py_ver = f'{sys.version_info.major}.{sys.version_info.minor}'
            # 先执行一次极简用例以完成 worker 预热
            ok_files = {'tests/test_ok.py': 'def test_ok():\n    assert True\n'}
            ok_impl = PytestImplementation(
                source=package_from_files(ok_files),
                python_version=py_ver,
                main_file='tests/test_ok.py',
                inputs=('base_url',),
            )
            warmup_outcome = runner.run_one(
                RevisionInput(
                    testpoint_id='tp-warm-ok',
                    revision_ver=1,
                    implementation=ok_impl,
                    files=ok_files,
                    bindings={'base_url': self.base_url},
                )
            )
            self.assertEqual(warmup_outcome.status, 'passed')

            hang_files = {
                'tests/test_hang.py': (
                    'import os, httpx\n'
                    'def test_hang():\n'
                    '    base = os.environ["STSD_BASE_URL"]\n'
                    '    with httpx.Client(trust_env=False, timeout=None) as c:\n'
                    '        c.get(base + "/hang")\n'
                )
            }
            hang_impl = PytestImplementation(
                source=package_from_files(hang_files),
                python_version=py_ver,
                main_file='tests/test_hang.py',
                inputs=('base_url',),
            )
            started = time.perf_counter()
            outcome = runner.run_one(
                RevisionInput(
                    testpoint_id='tp-warm-hang',
                    revision_ver=1,
                    implementation=hang_impl,
                    files=hang_files,
                    bindings={'base_url': self.base_url},
                )
            )
            elapsed = time.perf_counter() - started
            self.assertEqual(outcome.status, 'failed')
            self.assertEqual(outcome.outcome_kind, 'timeout')
            self.assertLess(elapsed, 6.0)
        finally:
            platform.close()


if __name__ == '__main__':
    unittest.main()
