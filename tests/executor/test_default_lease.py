'''执行器默认租约与配置默认值测试。'''

from __future__ import annotations

import inspect
import unittest

from stsd.config import ExecutionSettings
from stsd.executor.executor import Executor
from stsd.executor.worker import TaskQueueWorker


class DefaultLeaseTest(unittest.TestCase):
    def test_lease_seconds_defaults_to_ten_minutes(self) -> None:
        self.assertEqual(ExecutionSettings().lease_seconds, 600.0)
        self.assertEqual(
            inspect.signature(Executor)
            .parameters['lease_seconds']
            .default,
            600.0,
        )
        self.assertEqual(
            inspect.signature(TaskQueueWorker)
            .parameters['lease_seconds']
            .default,
            600.0,
        )


if __name__ == '__main__':
    unittest.main()
