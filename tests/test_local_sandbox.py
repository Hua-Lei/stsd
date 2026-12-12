'''本地子进程沙箱的单元测试。'''

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

from stsd.executor.adapters.sandbox.local import LocalSandboxFactory
from stsd.executor.records import EnvironmentSignature

ENVIRONMENT = EnvironmentSignature(
    kind='pytest', runtime_version='3.14', dependencies=()
)


class LocalSandboxTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / 'sandboxes'
        self.factory = LocalSandboxFactory(self.root)
        self.sandbox = self.factory.create(ENVIRONMENT)

    def tearDown(self) -> None:
        self.sandbox.close()
        self._tmp.cleanup()

    def test_write_and_read_files(self) -> None:
        self.sandbox.write_file('a/b.txt', 'hello')
        self.assertEqual(self.sandbox.read_file('a/b.txt'), 'hello')

        workspace = self.sandbox.new_workspace('rev-1')
        workspace.write_file('tests/test_demo.py', 'x = 1\n')
        self.assertEqual(
            workspace.read_file('tests/test_demo.py'), 'x = 1\n'
        )
        workspace.cleanup()
        self.assertFalse(workspace.root.exists())

    def test_workspace_context_manager_cleans_up(self) -> None:
        with self.sandbox.workspace('rev-2') as workspace:
            root = workspace.root
            workspace.write_file('a.py', 'x = 1\n')
            self.assertTrue(root.exists())
        self.assertFalse(root.exists())

    def test_workspace_context_manager_cleans_up_on_error(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.sandbox.workspace('rev-3') as workspace:
                root = workspace.root
                raise RuntimeError('boom')
        self.assertFalse(root.exists())

    def test_run_command_and_environment(self) -> None:
        result = self.sandbox.run(
            [sys.executable, '-c', 'import os; print(os.environ["X"])'],
            env={'X': 'value'},
            timeout=10,
        )
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout.strip(), 'value')
        self.assertFalse(result.timed_out)

    def test_timeout_returns_timed_out_result(self) -> None:
        started = time.perf_counter()
        result = self.sandbox.run(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            timeout=0.2,
        )
        elapsed = time.perf_counter() - started
        self.assertTrue(result.timed_out)
        self.assertEqual(result.exit_code, -9)
        self.assertLess(elapsed, 5)

    def test_timeout_keeps_sandbox_healthy(self) -> None:
        self.sandbox.run(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            timeout=0.2,
        )
        self.assertTrue(self.sandbox.is_healthy)

    def test_missing_command_returns_nonzero(self) -> None:
        result = self.sandbox.run(
            ['definitely-not-a-command-xyz'], timeout=10
        )
        self.assertEqual(result.exit_code, 127)

    def test_path_escape_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.sandbox.write_file('../outside.txt', 'x')
        with self.assertRaises(ValueError):
            self.sandbox.new_workspace('../outside')

    def test_close_removes_sandbox_root(self) -> None:
        root = self.sandbox.root
        self.sandbox.close()
        self.assertFalse(root.exists())
        self.assertFalse(self.sandbox.is_healthy)


if __name__ == '__main__':
    unittest.main()
