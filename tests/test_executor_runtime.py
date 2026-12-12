'''执行器运行时配置的测试。'''

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from stsd.bootstrap import bootstrap
from stsd.config import ExecutionSettings


class ExecutionRuntimeTest(unittest.TestCase):
    def test_default_runtime_is_local(self) -> None:
        with patch.dict(os.environ, {'STSD_RUNTIME': 'local'}):
            self.assertEqual(ExecutionSettings().runtime, 'local')

    def test_docker_settings_are_read(self) -> None:
        environment = {
            'STSD_RUNTIME': 'docker',
            'STSD_DOCKER_IMAGE': 'python',
            'STSD_DOCKER_NETWORK': 'host',
        }
        with patch.dict(os.environ, environment):
            settings = ExecutionSettings()
            self.assertEqual(settings.runtime, 'docker')
            self.assertEqual(settings.docker_image, 'python')
            self.assertEqual(settings.docker_network, 'host')

    def test_invalid_runtime_is_rejected_before_assembly(self) -> None:
        with patch.dict(os.environ, {'STSD_RUNTIME': 'podman'}), self.assertRaises(
            ValueError
        ):
            bootstrap(None)  # type: ignore[arg-type]


if __name__ == '__main__':
    unittest.main()
