'''pytest 平台适配器。

平台适配器知道解释器、依赖怎么装、入口命令怎么拼，以及退出码怎么映射成
修订级结论；沙箱端口只知道执行命令和文件进出。用例级明细走 pytest 原生
``--junitxml``，HTTP 现场证据走内置的极薄插件，平台只负责读回并解析成
平台无关的契约对象。
'''

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from xml.etree import ElementTree

from stsd.executor.errors import EnvironmentBuildFailed, ExecutionTimeout
from stsd.executor.ports import Sandbox, Workspace
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
    PlatformResult,
    PlatformStatus,
)
from stsd.shared.execution import CheckResult, HttpTrace
from stsd.shared.implementation import Implementation

from ._warm_worker import WarmWorkerPool

_OUTPUT_LIMIT = 20000
_ERROR_LIMIT = 2000
_MESSAGE_LIMIT = 4000
_TRACE_LIMIT = 100

_JUNIT_FILE = '_stsd_junit.xml'
_TRACE_FILE = '_stsd_traces.json'
_BATCH_REPORT_FILE = '_stsd_batch.json'
_TRACE_PLUGIN_MODULE = '_stsd_http_traces'
_TRACE_PLUGIN_FILE = f'{_TRACE_PLUGIN_MODULE}.py'
_TRACE_PLUGIN_SOURCE = (
    Path(__file__)
    .with_name('_http_traces_plugin.py')
    .read_text(encoding='utf-8')
)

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
        python: str = 'python',
        install_pytest: bool = False,
        install_requirements: bool = True,
        install_timeout: float = 600.0,
        http_timeout: float | None = 4.0,
        warm_worker: bool = False,
    ) -> None:
        self._python = python
        self._install_pytest = install_pytest
        self._install_requirements = install_requirements
        self._install_timeout = install_timeout
        self._http_timeout = http_timeout
        self._warm_pool = WarmWorkerPool(python) if warm_worker else None

    def warmup(self) -> None:
        if self._warm_pool is not None:
            self._warm_pool.warmup()

    def close(self) -> None:
        if self._warm_pool is not None:
            self._warm_pool.close()

    def environment_signature(
        self, implementation: Implementation
    ) -> EnvironmentSignature:
        return EnvironmentSignature(
            kind=self.kind,
            runtime_version=implementation.python_version,
            dependencies=implementation.pip,
        )

    def prepare(
        self, sandbox: Sandbox, implementation: Implementation
    ) -> None:
        if self._install_pytest:
            self._pip_install(sandbox, ('pytest',))

        requirements = implementation.pip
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
            'PYTHONPATH': '.',
            **_binding_env(bindings),
        }
        if (
            self._http_timeout is not None
            and self._http_timeout > 0
            and 'STSD_HTTP_TIMEOUT' not in environment
        ):
            environment['STSD_HTTP_TIMEOUT'] = str(self._http_timeout)

        result: CommandResult | None = None
        workspace_root = getattr(workspace, 'root', None)
        if self._warm_pool is not None and isinstance(workspace_root, Path):
            result = self._warm_pool.run(
                cwd=workspace_root,
                main_file=implementation.main_file,
                env=environment,
                junit=_JUNIT_FILE,
                timeout=timeout,
            )

        if result is None:
            workspace.write_file(_TRACE_PLUGIN_FILE, _TRACE_PLUGIN_SOURCE)
            command = [
                self._python,
                '-m',
                'pytest',
                implementation.main_file,
                '-p',
                'no:cacheprovider',
                '-p',
                _TRACE_PLUGIN_MODULE,
                f'--junitxml={_JUNIT_FILE}',
                '-q',
                '--tb=short',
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
            checks=_read_checks(workspace),
            http_traces=_read_traces(workspace),
        )

    def run_batch(
        self,
        workspace: Workspace,
        items: Sequence[tuple[Implementation, Mapping[str, str]]],
        bindings: Mapping[str, str],
        timeout: float,
    ) -> list[PlatformResult | None]:
        '''在单次 pytest 进程中批量运行同环境同绑定的修订。

        某修订若出现收集错误或结果缺失，该槽位返回 ``None`` 以便上层
        自动回落单条隔离重跑。
        '''
        workspace.write_file(_TRACE_PLUGIN_FILE, _TRACE_PLUGIN_SOURCE)
        entry_files: list[str] = []
        for idx, (implementation, files) in enumerate(items):
            prefix = f'cases/rev_{idx}'
            for path, content in files.items():
                workspace.write_file(f'{prefix}/{path}', content)
            entry_files.append(f'{prefix}/{implementation.main_file}')

        environment = {
            'PYTHONUNBUFFERED': '1',
            'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONPATH': '.',
            'STSD_BATCH_REPORT': _BATCH_REPORT_FILE,
            **_binding_env(bindings),
        }
        if (
            self._http_timeout is not None
            and self._http_timeout > 0
            and 'STSD_HTTP_TIMEOUT' not in environment
        ):
            environment['STSD_HTTP_TIMEOUT'] = str(self._http_timeout)
        command = [
            self._python,
            '-m',
            'pytest',
            *entry_files,
            '--import-mode=importlib',
            '-p',
            'no:cacheprovider',
            '-p',
            _TRACE_PLUGIN_MODULE,
            '-q',
            '--tb=short',
        ]
        result = workspace.run(command, env=environment, timeout=timeout)
        if result.timed_out:
            return [None] * len(items)
        try:
            payload = json.loads(workspace.read_file(_BATCH_REPORT_FILE))
        except Exception:  # noqa: BLE001 - 批量报告异常时整批回落单条
            return [None] * len(items)
        if not isinstance(payload, dict):
            return [None] * len(items)

        checks_map = payload.get('checks') or {}
        traces_map = payload.get('traces') or {}
        errors_map = payload.get('errors') or {}

        outcomes: list[PlatformResult | None] = []
        for idx in range(len(items)):
            rev = f'rev_{idx}'
            if errors_map.get(rev):
                outcomes.append(None)
                continue
            raw_checks = checks_map.get(rev) or []
            if not raw_checks:
                outcomes.append(None)
                continue
            checks = tuple(
                CheckResult(
                    name=str(item.get('name', '')),
                    status=str(item.get('status', 'error')),
                    duration_ms=round(float(item.get('duration_ms', 0.0) or 0.0), 1),
                    message=str(item.get('message', ''))[-_MESSAGE_LIMIT:],
                )
                for item in raw_checks
            )
            traces = _parse_traces(traces_map.get(rev) or [])
            if any(c.status == 'error' for c in checks):
                status: PlatformStatus = 'error'
            elif any(c.status == 'failed' for c in checks):
                status = 'failed'
            else:
                status = 'passed'
            passed = sum(1 for c in checks if c.status == 'passed')
            failed = sum(1 for c in checks if c.status == 'failed')
            errors = sum(1 for c in checks if c.status == 'error')
            parts = [f'{passed} passed, {failed} failed, {errors} error']
            for check in checks:
                if check.message:
                    parts.append(f'[{check.name}] {check.message}')
            output = '\n'.join(parts)[-_OUTPUT_LIMIT:]
            outcomes.append(
                PlatformResult(
                    status=status,
                    output=output,
                    checks=checks,
                    http_traces=traces,
                )
            )
        return outcomes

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


# --------------------------------------------------------------------------- 留证
def _read_checks(workspace: Workspace) -> tuple[CheckResult, ...]:
    '''读原生 junit 报告；文件缺失或解析失败时平滑降级为空。'''
    try:
        content = workspace.read_file(_JUNIT_FILE)
    except Exception:  # noqa: BLE001 - 证据文件缺失时降级为空
        return ()
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        return ()

    checks: list[CheckResult] = []
    for case in root.iter('testcase'):
        failure = case.find('failure')
        error = case.find('error')
        skipped = case.find('skipped')
        if skipped is not None:
            status = 'skipped'
            detail = ''
        elif failure is not None:
            status = 'failed'
            detail = _case_message(failure)
        elif error is not None:
            status = 'error'
            detail = _case_message(error)
        else:
            status = 'passed'
            detail = ''
        checks.append(
            CheckResult(
                name=case.get('name', ''),
                status=status,
                duration_ms=_case_duration_ms(case),
                message=detail,
            )
        )
    return tuple(checks)


def _case_duration_ms(case: ElementTree.Element) -> float:
    try:
        return round(float(case.get('time', '0') or 0) * 1000, 1)
    except ValueError:
        return 0.0


def _case_message(element: ElementTree.Element) -> str:
    summary = element.get('message', '')
    detail = (element.text or '').strip()
    text = '\n'.join(part for part in (summary, detail) if part)
    return text[-_MESSAGE_LIMIT:]


def _parse_traces(data: object) -> tuple[HttpTrace, ...]:
    if not isinstance(data, list):
        return ()
    traces: list[HttpTrace] = []
    for item in data[:_TRACE_LIMIT]:
        try:
            traces.append(HttpTrace.from_dict(item))
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(traces)


def _read_traces(workspace: Workspace) -> tuple[HttpTrace, ...]:
    '''读内置插件交付的 HTTP 现场；文件缺失或解析失败时降级为空。'''
    try:
        content = workspace.read_file(_TRACE_FILE)
    except Exception:  # noqa: BLE001 - 证据文件缺失时降级为空
        return ()
    try:
        data = json.loads(content)
    except ValueError:
        return ()
    return _parse_traces(data)


# --------------------------------------------------------------------------- 输出
def _output(result: CommandResult) -> str:
    '''stdout 与 stderr 拼成一段原始输出，超出上限时只留尾部。'''
    text = '\n'.join(
        part.rstrip() for part in (result.stdout, result.stderr) if part
    )
    return text[-_OUTPUT_LIMIT:]


def _binding_env(bindings: Mapping[str, str]) -> dict[str, str]:
    environment: dict[str, str] = {}
    for name, value in bindings.items():
        if name.startswith('STSD_'):
            key = re.sub(r'[^A-Za-z0-9_]', '_', name).upper()
            if key == 'STSD_':
                raise ValueError(f'invalid binding name {name!r}')
            environment[key] = str(value)
            continue
        key = re.sub(r'[^A-Za-z0-9]', '_', name).strip('_').upper()
        if not key:
            raise ValueError(f'invalid binding name {name!r}')
        environment[f'STSD_{key}'] = str(value)
    return environment


def _output_suffix(result: CommandResult) -> str:
    output = (result.stdout + result.stderr).strip()
    return f': {output[-_ERROR_LIMIT:]}' if output else ''
