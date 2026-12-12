'''执行器沙箱契约与 Runner 健康重建的测试。'''

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from stsd.executor.adapters.sandbox.docker import (
    DockerSandboxFactory,
    SdkDockerClient,
)
from stsd.executor.adapters.sandbox.local import LocalSandboxFactory
from stsd.executor.errors import EnvironmentBuildFailed
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
    PlatformResult,
    RevisionInput,
)
from stsd.executor.runner import RevisionRunner
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)

ENVIRONMENT = EnvironmentSignature(
    kind='pytest', runtime_version='3.14', dependencies=()
)


# ---------------------------------------------------------------------------
# 环境签名
# ---------------------------------------------------------------------------
class EnvironmentSignatureTest(unittest.TestCase):
    def test_signature_is_pure_platform_declaration(self) -> None:
        signature = EnvironmentSignature(
            kind='pytest',
            runtime_version='3.14',
            dependencies=('requests==2.0',),
        )
        self.assertFalse(hasattr(signature, 'sandbox_image'))
        self.assertEqual(signature.kind, 'pytest')
        self.assertEqual(signature.runtime_version, '3.14')
        self.assertEqual(signature.dependencies, ('requests==2.0',))

    def test_sort_key_orders_by_kind_then_runtime_then_dependencies(
        self,
    ) -> None:
        first = EnvironmentSignature('pytest', '3.13', ('a==1',))
        second = EnvironmentSignature('pytest', '3.14', ('a==1',))
        third = EnvironmentSignature('pytest', '3.14', ('b==1',))
        self.assertLess(first.sort_key(), second.sort_key())
        self.assertLess(second.sort_key(), third.sort_key())


# ---------------------------------------------------------------------------
# 镜像映射与资源限额
# ---------------------------------------------------------------------------
class FakeDockerClient:
    def __init__(self) -> None:
        self.created: list[tuple[str, str, str, str | None]] = []
        self.removed: list[Any] = []

    def create_container(
        self,
        image: str,
        *,
        name: str,
        workdir: str,
        network: str | None,
    ) -> Any:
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
        return CommandResult(exit_code=0, stdout='', stderr='')

    def put_file(self, *args: Any) -> None:
        return None

    def get_file(self, container: Any, path: str) -> str:
        raise FileNotFoundError(path)

    def remove(self, container: Any) -> None:
        self.removed.append(container)

    def close(self) -> None:
        return None


class _TimeoutDockerClient(FakeDockerClient):
    def exec(
        self,
        container: Any,
        argv: Sequence[str],
        *,
        workdir: str,
        env: Mapping[str, str] | None,
        timeout: float | None,
    ) -> CommandResult:
        return CommandResult(
            exit_code=-9,
            stdout='',
            stderr='docker exec timed out',
            timed_out=True,
        )


class DockerSandboxFactoryTest(unittest.TestCase):
    def test_pytest_environment_maps_to_runtime_image(self) -> None:
        client = FakeDockerClient()
        factory = DockerSandboxFactory(
            client=client, image_prefix='python'
        )
        factory.create(ENVIRONMENT)
        self.assertEqual(client.created[0][0], 'python:3.14-slim')

    def test_image_prefix_is_configurable(self) -> None:
        client = FakeDockerClient()
        factory = DockerSandboxFactory(
            client=client, image_prefix='registry.local/python'
        )
        factory.create(ENVIRONMENT)
        self.assertEqual(
            client.created[0][0], 'registry.local/python:3.14-slim'
        )

    def test_custom_resolver_replaces_default_mapping(self) -> None:
        client = FakeDockerClient()
        factory = DockerSandboxFactory(
            client=client,
            image_resolver=lambda environment: (
                f'custom/{environment.runtime_version}'
            ),
        )
        factory.create(ENVIRONMENT)
        self.assertEqual(client.created[0][0], 'custom/3.14')

    def test_unknown_environment_kind_has_no_image(self) -> None:
        factory = DockerSandboxFactory(client=FakeDockerClient())
        with self.assertRaises(EnvironmentBuildFailed):
            factory.create(
                EnvironmentSignature(
                    kind='http_spec', runtime_version='1', dependencies=()
                )
            )


class FakeSdkContainer:
    def __init__(self, block: bool = False) -> None:
        self.block = block
        self.removed = False

    def exec_run(
        self,
        argv: Sequence[str],
        *,
        workdir: str,
        environment: Mapping[str, str],
        demux: bool,
    ) -> tuple[int, tuple[bytes, bytes]]:
        if self.block:
            time.sleep(0.3)
        return 0, (b'out', b'err')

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


class SdkDockerClientLimitsTest(unittest.TestCase):
    def create(self, client: FakeSdkClient, **kwargs: Any) -> None:
        SdkDockerClient(client, **kwargs).create_container(  # type: ignore[arg-type]
            'python:3.14-slim',
            name='name-1',
            workdir='/workspace',
            network=None,
        )

    def test_default_container_limits_are_applied(self) -> None:
        sdk = FakeSdkClient(FakeSdkContainer())
        self.create(sdk)
        assert sdk.run_options is not None
        self.assertEqual(sdk.run_options['mem_limit'], '512m')
        self.assertEqual(sdk.run_options['nano_cpus'], 1_000_000_000)
        self.assertEqual(sdk.run_options['pids_limit'], 128)

    def test_limits_are_configurable(self) -> None:
        sdk = FakeSdkClient(FakeSdkContainer())
        self.create(
            sdk, mem_limit='1g', nano_cpus=2_000_000_000, pids_limit=64
        )
        assert sdk.run_options is not None
        self.assertEqual(sdk.run_options['mem_limit'], '1g')
        self.assertEqual(sdk.run_options['nano_cpus'], 2_000_000_000)
        self.assertEqual(sdk.run_options['pids_limit'], 64)

    def test_timeout_returns_result_instead_of_raising(self) -> None:
        container = FakeSdkContainer(block=True)
        sdk = FakeSdkClient(container)
        client = SdkDockerClient(sdk)  # type: ignore[arg-type]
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


# ---------------------------------------------------------------------------
# 统一超时契约与 is_healthy
# ---------------------------------------------------------------------------
class SandboxTimeoutContractTest(unittest.TestCase):
    def test_docker_timeout_returns_timed_out_and_marks_unhealthy(
        self,
    ) -> None:
        factory = DockerSandboxFactory(client=_TimeoutDockerClient())
        sandbox = factory.create(ENVIRONMENT)
        result = sandbox.run(['python', '-m', 'pytest'], timeout=1.0)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.exit_code, -9)
        self.assertFalse(sandbox.is_healthy)

    def test_local_timeout_returns_timed_out_and_stays_healthy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            factory = LocalSandboxFactory(Path(tmp) / 'sandboxes')
            sandbox = factory.create(ENVIRONMENT)
            try:
                result = sandbox.run(
                    [sys.executable, '-c', 'import time; time.sleep(30)'],
                    timeout=0.2,
                )
                self.assertTrue(result.timed_out)
                self.assertEqual(result.exit_code, -9)
                self.assertTrue(sandbox.is_healthy)
            finally:
                sandbox.close()

    def test_closed_sandboxes_report_unhealthy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = LocalSandboxFactory(Path(tmp) / 'sandboxes').create(
                ENVIRONMENT
            )
            self.assertTrue(sandbox.is_healthy)
            sandbox.close()
            self.assertFalse(sandbox.is_healthy)


# ---------------------------------------------------------------------------
# workspace 上下文管理器
# ---------------------------------------------------------------------------
class WorkspaceContextTest(unittest.TestCase):
    def test_local_workspace_cleanup_on_normal_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = LocalSandboxFactory(Path(tmp) / 'sandboxes').create(
                ENVIRONMENT
            )
            try:
                with sandbox.workspace('rev-1') as workspace:
                    root = workspace.root
                    workspace.write_file('a.py', 'x = 1\n')
                    self.assertTrue(root.exists())
                self.assertFalse(root.exists())
            finally:
                sandbox.close()

    def test_local_workspace_cleanup_on_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = LocalSandboxFactory(Path(tmp) / 'sandboxes').create(
                ENVIRONMENT
            )
            try:
                with self.assertRaises(
                    RuntimeError
                ), sandbox.workspace('rev-2') as workspace:
                    root = workspace.root
                    raise RuntimeError('boom')
                self.assertFalse(root.exists())
            finally:
                sandbox.close()

    def test_docker_workspace_cleanup_on_exception(self) -> None:
        client = FakeDockerClient()
        sandbox = DockerSandboxFactory(client=client).create(ENVIRONMENT)
        calls: list[list[str]] = []

        def exec_in(
            container: Any,
            argv: Sequence[str],
            *,
            workdir: str,
            env: Mapping[str, str] | None,
            timeout: float | None,
        ) -> CommandResult:
            calls.append(list(argv))
            return CommandResult(exit_code=0, stdout='', stderr='')

        client.exec = exec_in  # type: ignore[method-assign]
        with self.assertRaises(RuntimeError), sandbox.workspace('tp-1'):
            raise RuntimeError('boom')
        self.assertIn(['rm', '-rf', '/workspace/tp-1'], calls)


# ---------------------------------------------------------------------------
# Runner 健康检查与沙箱重建
# ---------------------------------------------------------------------------
class FakeWorkspace:
    def __init__(self, sandbox: FakeSandbox, name: str) -> None:
        self.sandbox = sandbox
        self.name = name
        self.files: dict[str, str] = {}
        self.cleaned = False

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
        return CommandResult(exit_code=0, stdout='', stderr='')

    def cleanup(self) -> None:
        self.cleaned = True
        if self.sandbox.break_on_cleanup:
            # 模拟 Docker 超时：容器已被丢弃，沙箱不能再复用。
            self.sandbox.healthy = False


class FakeSandbox:
    def __init__(self, signature: EnvironmentSignature) -> None:
        self.signature = signature
        self.healthy = True
        self.break_on_cleanup = True
        self.closed = False
        self.workspaces: list[FakeWorkspace] = []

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
        workspace = FakeWorkspace(self, name)
        self.workspaces.append(workspace)
        return workspace

    @contextmanager
    def workspace(self, name: str) -> Iterator[FakeWorkspace]:
        workspace = self.new_workspace(name)
        try:
            yield workspace
        finally:
            workspace.cleanup()

    @property
    def is_healthy(self) -> bool:
        return self.healthy and not self.closed

    def close(self) -> None:
        self.closed = True


class FakeSandboxFactory:
    def __init__(self) -> None:
        self.created: list[FakeSandbox] = []

    def create(self, environment: EnvironmentSignature) -> FakeSandbox:
        sandbox = FakeSandbox(environment)
        self.created.append(sandbox)
        return sandbox


class FakePlatform:
    kind = 'pytest'

    def __init__(self) -> None:
        self.runs: list[str] = []

    def environment_signature(
        self, implementation: PytestImplementation
    ) -> EnvironmentSignature:
        return EnvironmentSignature(
            kind='pytest',
            runtime_version=implementation.python_version,
            dependencies=implementation.pip,
        )

    def prepare(
        self, sandbox: Any, implementation: PytestImplementation
    ) -> None:
        return None

    def run(
        self,
        workspace: Any,
        implementation: PytestImplementation,
        files: Mapping[str, str],
        bindings: Mapping[str, str],
        timeout: float,
    ) -> PlatformResult:
        self.runs.append(implementation.main_file)
        return PlatformResult(
            status='passed', output=f'ran {implementation.main_file}'
        )


class RevisionRunnerRebuildTest(unittest.TestCase):
    def make_input(self, name: str) -> RevisionInput:
        main_file = f'tests/test_{name}.py'
        files = {main_file: f'def test_{name}():\n    assert True\n'}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version='3.14',
            main_file=main_file,
        )
        return RevisionInput(
            testpoint_id=name,
            revision_ver=1,
            implementation=implementation,
            files=files,
            bindings={'base_url': 'http://example.test'},
        )

    def test_unhealthy_sandbox_is_rebuilt_for_next_revision(self) -> None:
        factory = FakeSandboxFactory()
        platform = FakePlatform()
        runner = RevisionRunner(factory, platform, revision_timeout=5)
        outcomes = runner.run(
            [self.make_input('first'), self.make_input('second')]
        )

        self.assertEqual(
            [outcome.status for outcome in outcomes], ['passed', 'passed']
        )
        self.assertEqual(platform.runs, ['tests/test_first.py', 'tests/test_second.py'])
        self.assertEqual(len(factory.created), 2)
        self.assertTrue(factory.created[0].closed)
        self.assertTrue(factory.created[1].closed)
        self.assertTrue(
            all(
                workspace.cleaned
                for sandbox in factory.created
                for workspace in sandbox.workspaces
            )
        )

    def test_healthy_sandbox_is_reused(self) -> None:
        factory = FakeSandboxFactory()
        platform = FakePlatform()
        sandbox = FakeSandbox(ENVIRONMENT)
        sandbox.break_on_cleanup = False
        factory.create = lambda environment: sandbox  # type: ignore[method-assign]
        runner = RevisionRunner(factory, platform, revision_timeout=5)
        outcomes = runner.run(
            [self.make_input('first'), self.make_input('second')]
        )
        self.assertEqual(
            [outcome.status for outcome in outcomes], ['passed', 'passed']
        )
        self.assertEqual(len(sandbox.workspaces), 2)


if __name__ == '__main__':
    unittest.main()
