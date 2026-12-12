'''Docker SDK 沙箱的命令与生命周期测试（不依赖真实 docker）。'''

from __future__ import annotations

import time
import unittest
from collections.abc import Mapping, Sequence
from typing import Any

from docker.errors import DockerException

from stsd.executor.adapters.sandbox.docker import (
    DockerSandboxFactory,
    SdkDockerClient,
)
from stsd.executor.errors import (
    EnvironmentBuildFailed,
    SandboxBroken,
)
from stsd.executor.records import CommandResult, EnvironmentSignature

ENVIRONMENT = EnvironmentSignature(
    kind='pytest',
    runtime_version='3.14',
    dependencies=(),
)


class FakeDockerClient:
    def __init__(self) -> None:
        self.created: list[tuple[str, str, str, str | None]] = []
        self.execs: list[
            tuple[list[str], str, dict[str, str], float | None]
        ] = []
        self.files: dict[str, str] = {}
        self.removed: list[Any] = []
        self.create_error: Exception | None = None
        self.exec_error: Exception | None = None

    def create_container(
        self,
        image: str,
        *,
        name: str,
        workdir: str,
        network: str | None,
    ) -> Any:
        if self.create_error is not None:
            raise self.create_error
        self.created.append((image, name, workdir, network))
        return 'container-1'

    def exec(
        self,
        container: Any,
        argv: Sequence[str],
        *,
        workdir: str,
        env: Mapping[str, str] | None,
        timeout: float | None,
    ) -> CommandResult:
        self.execs.append(
            (list(argv), workdir, dict(env or {}), timeout)
        )
        if self.exec_error is not None:
            raise self.exec_error
        return CommandResult(exit_code=0, stdout='', stderr='')

    def put_file(
        self,
        container: Any,
        directory: str,
        filename: str,
        content: str,
    ) -> None:
        self.files[f'{directory}/{filename}'] = content

    def get_file(self, container: Any, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def remove(self, container: Any) -> None:
        self.removed.append(container)

    def close(self) -> None:
        return None


class DockerSandboxTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeDockerClient()
        self.factory = DockerSandboxFactory(
            client=self.client,
            network='host',
        )
        self.sandbox = self.factory.create(ENVIRONMENT)

    def tearDown(self) -> None:
        self.sandbox.close()

    def test_factory_starts_expected_image(self) -> None:
        image, name, workdir, network = self.client.created[0]
        self.assertEqual(image, 'python:3.14-slim')
        self.assertTrue(name.startswith('stsd-sandbox-'))
        self.assertEqual(workdir, '/workspace')
        self.assertEqual(network, 'host')

    def test_factory_start_failure_raises(self) -> None:
        self.client.create_error = DockerException('no daemon')
        factory = DockerSandboxFactory(client=self.client)
        with self.assertRaises(EnvironmentBuildFailed):
            factory.create(ENVIRONMENT)

    def test_write_and_read_file(self) -> None:
        self.sandbox.write_file('requirements.txt', 'requests==2.0')
        self.assertEqual(
            self.sandbox.read_file('requirements.txt'), 'requests==2.0'
        )

    def test_workspace_file_and_cleanup(self) -> None:
        workspace = self.sandbox.new_workspace('tp-1')
        workspace.write_file('tests/test_demo.py', 'x = 1\n')
        self.assertEqual(
            workspace.read_file('tests/test_demo.py'), 'x = 1\n'
        )
        workspace.cleanup()
        self.assertIn(
            ['rm', '-rf', '/workspace/tp-1'],
            [command for command, *_ in self.client.execs],
        )

    def test_run_passes_workdir_and_environment(self) -> None:
        workspace = self.sandbox.new_workspace('tp-1')
        result = workspace.run(
            ['python', '-m', 'pytest'],
            env={'STSD_BASE_URL': 'http://example.test'},
            timeout=5,
        )
        self.assertEqual(result.exit_code, 0)
        command, workdir, environment, timeout = self.client.execs[-1]
        self.assertEqual(command, ['python', '-m', 'pytest'])
        self.assertEqual(workdir, '/workspace/tp-1')
        self.assertEqual(
            environment, {'STSD_BASE_URL': 'http://example.test'}
        )
        self.assertEqual(timeout, 5)

    def test_run_error_propagates(self) -> None:
        self.client.exec_error = SandboxBroken('container died')
        with self.assertRaises(SandboxBroken):
            self.sandbox.run(['python', '-m', 'pytest'], timeout=1)

    def test_path_escape_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.sandbox.write_file('../outside.txt', 'x')

    def test_close_removes_container(self) -> None:
        self.sandbox.close()
        self.assertIn('container-1', self.client.removed)


class FakeSdkContainer:
    def __init__(self, *, block: bool = False) -> None:
        self.block = block
        self.exec_calls: list[dict[str, Any]] = []
        self.removed = False
        self.archives: dict[str, bytes] = {}

    def exec_run(
        self,
        argv: Sequence[str],
        *,
        workdir: str,
        environment: Mapping[str, str],
        demux: bool,
    ) -> tuple[int, tuple[bytes, bytes]]:
        self.exec_calls.append(
            {
                'argv': list(argv),
                'workdir': workdir,
                'environment': dict(environment),
                'demux': demux,
            }
        )
        if self.block:
            time.sleep(0.3)
        return 0, (b'out', b'err')

    def put_archive(self, path: str, data: bytes) -> None:
        self.archives[path] = data

    def get_archive(self, path: str) -> tuple[list[bytes], dict[str, Any]]:
        raise AssertionError('not used')

    def remove(self, force: bool = False) -> None:
        self.removed = True


class FakeSdkClient:
    def __init__(self, container: FakeSdkContainer) -> None:
        self.container = container
        self.containers = self
        self.run_options: dict[str, Any] | None = None
        self.closed = False

    def run(self, **options: Any) -> FakeSdkContainer:
        self.run_options = options
        return self.container

    def get(self, name: str) -> FakeSdkContainer:
        return self.container

    def close(self) -> None:
        self.closed = True


class SdkDockerClientTest(unittest.TestCase):
    def test_create_and_exec_use_sdk(self) -> None:
        container = FakeSdkContainer()
        sdk = FakeSdkClient(container)
        client = SdkDockerClient(sdk)  # type: ignore[arg-type]
        created = client.create_container(
            'python:3.14-slim',
            name='name-1',
            workdir='/workspace',
            network='host',
        )
        self.assertIs(created, container)
        result = client.exec(
            container,
            ['python', '-m', 'pytest'],
            workdir='/workspace/tp-1',
            env={'A': 'B'},
            timeout=10,
        )
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout, 'out')
        self.assertEqual(result.stderr, 'err')
        self.assertEqual(container.exec_calls[0]['workdir'], '/workspace/tp-1')
        self.assertEqual(container.exec_calls[0]['environment'], {'A': 'B'})
        self.assertTrue(container.exec_calls[0]['demux'])
        assert sdk.run_options is not None
        self.assertEqual(sdk.run_options['mem_limit'], '512m')
        self.assertEqual(sdk.run_options['nano_cpus'], 1_000_000_000)
        self.assertEqual(sdk.run_options['pids_limit'], 128)

    def test_exec_timeout_returns_result_and_discards_container(self) -> None:
        container = FakeSdkContainer(block=True)
        client = SdkDockerClient(FakeSdkClient(container))  # type: ignore[arg-type]
        result = client.exec(
            container,
            ['sleep', '30'],
            workdir='/workspace',
            env=None,
            timeout=0.01,
        )
        self.assertTrue(result.timed_out)
        self.assertEqual(result.exit_code, -9)
        self.assertEqual(result.stderr, 'docker exec timed out')
        self.assertTrue(container.removed)

    def test_create_failure_raises_environment_error(self) -> None:
        class FailingClient(FakeSdkClient):
            def run(self, **options: Any) -> FakeSdkContainer:
                raise DockerException('no daemon')

        client = SdkDockerClient(FailingClient(FakeSdkContainer()))  # type: ignore[arg-type]
        with self.assertRaises(EnvironmentBuildFailed):
            client.create_container(
                'python:3.14-slim',
                name='name-1',
                workdir='/workspace',
                network=None,
            )

    def test_demux_output_is_decoded(self) -> None:
        container = FakeSdkContainer()
        client = SdkDockerClient(FakeSdkClient(container))  # type: ignore[arg-type]
        result = client.exec(
            container,
            ['x'],
            workdir='/workspace',
            env=None,
            timeout=1,
        )
        self.assertEqual(result.stdout, 'out')
        self.assertEqual(result.stderr, 'err')


if __name__ == '__main__':
    unittest.main()
