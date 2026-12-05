'''pytest 平台适配器。

平台适配器知道镜像/解释器、依赖怎么装、入口命令怎么拼，以及退出码怎么
映射成修订级结论；沙箱端口只知道执行命令和文件进出。交回去的只有状态和
原始输出，平台词汇到此为止。
'''

from __future__ import annotations

import re
import sys
from collections.abc import Mapping, Sequence

from stsd.executor.errors import EnvironmentBuildFailed, ExecutionTimeout
from stsd.executor.ports import Sandbox, Workspace
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
    PlatformResult,
    PlatformStatus,
)
from stsd.shared.implementation import Implementation

_OUTPUT_LIMIT = 20000
_ERROR_LIMIT = 2000

# pytest 退出码：0 全过，1 有用例失败，5 没收集到用例；
# 2 中断、3 内部错误、4 用法错误都算执行出错。
_EXIT_STATUS: dict[int, PlatformStatus] = {
    0: 'passed',
    1: 'failed',
    5: 'error',
}


class PytestPlatform:
    kind = 'pytest'

    def __init__(
        self,
        *,
        python: str = sys.executable,
        install_pytest: bool = False,
        install_requirements: bool = True,
        install_timeout: float = 600.0,
        image_prefix: str = 'python',
    ) -> None:
        self._python = python
        self._install_pytest = install_pytest
        self._install_requirements = install_requirements
        self._install_timeout = install_timeout
        self._image_prefix = image_prefix

    def environment_signature(
        self, implementation: Implementation
    ) -> EnvironmentSignature:
        requirements = implementation.requirements
        return EnvironmentSignature(
            kind=self.kind,
            dependencies=(
                f'python=={requirements.python_version}',
                *requirements.pip,
            ),
            sandbox_image=(
                f'{self._image_prefix}:{requirements.python_version}-slim'
            ),
        )

    def prepare(
        self, sandbox: Sandbox, implementation: Implementation
    ) -> None:
        if self._install_pytest:
            self._pip_install(sandbox, ('pytest',))

        requirements = implementation.requirements.pip
        if self._install_requirements and requirements:
            sandbox.write_file(
                'requirements.txt', '\n'.join(requirements) + '\n'
            )
            self._pip_install(sandbox, ('-r', 'requirements.txt'))

    def run(
        self,
        workspace: Workspace,
        implementation: Implementation,
        files: Mapping[str, str],
        bindings: Mapping[str, str],
        timeout: float,
    ) -> PlatformResult:
        for path, content in files.items():
            workspace.write_file(path, content)

        environment = {
            'PYTHONUNBUFFERED': '1',
            'PYTHONDONTWRITEBYTECODE': '1',
            **_binding_env(bindings),
        }
        command = [
            self._python,
            '-m',
            'pytest',
            implementation.runtime_spec.main_file,
            '-p',
            'no:cacheprovider',
            '-q',
        ]
        result = workspace.run(
            command, env=environment, timeout=timeout
        )
        if result.timed_out:
            raise ExecutionTimeout(
                'pytest timed out' + _output_suffix(result)
            )
        return PlatformResult(
            status=_EXIT_STATUS.get(result.exit_code, 'error'),
            output=_output(result),
        )

    def _pip_install(
        self, sandbox: Sandbox, arguments: Sequence[str]
    ) -> None:
        result = sandbox.run(
            [
                self._python,
                '-m',
                'pip',
                'install',
                '--disable-pip-version-check',
                '--no-input',
                *arguments,
            ],
            timeout=self._install_timeout,
        )
        if result.timed_out:
            raise EnvironmentBuildFailed(
                'pip install timed out' + _output_suffix(result)
            )
        if result.exit_code != 0:
            raise EnvironmentBuildFailed(
                f'pip install failed with exit code {result.exit_code}'
                + _output_suffix(result)
            )


def _output(result: CommandResult) -> str:
    '''stdout 与 stderr 拼成一段原始输出，超出上限时只留尾部。'''
    text = '\n'.join(
        part.rstrip() for part in (result.stdout, result.stderr) if part
    )
    return text[-_OUTPUT_LIMIT:]


def _binding_env(bindings: Mapping[str, str]) -> dict[str, str]:
    environment: dict[str, str] = {}
    for name, value in bindings.items():
        key = re.sub(r'[^A-Za-z0-9]', '_', name).strip('_').upper()
        if not key:
            raise ValueError(f'invalid binding name {name!r}')
        environment[f'STSD_{key}'] = str(value)
    return environment


def _output_suffix(result: CommandResult) -> str:
    output = (result.stdout + result.stderr).strip()
    return f': {output[-_ERROR_LIMIT:]}' if output else ''
