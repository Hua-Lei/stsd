'''k6 性能测试平台适配器。

通过 ``k6 run --summary-export`` 执行性能脚本并收集确定性指标与阈值结果：
- 退出码 0 表示脚本执行完成且所有阈值通过（passed）；
- 退出码 99 表示至少一条阈值未达标（failed）；
- 其余非 0 退出码表示脚本语法、配置或运行时出错（error）。

性能测试会发出大量请求，因此不记录全量 ``http_traces``，只交付聚合指标
``perf_metrics`` 以及阈值/check 映射后的 ``checks``。
'''

from __future__ import annotations

import io
import json
import logging
import os
import platform as std_platform
import re
import stat
import sys
import tarfile
import threading
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from stsd.executor.errors import EnvironmentBuildFailed, ExecutionTimeout
from stsd.executor.ports import Sandbox, Workspace
from stsd.executor.records import (
    CommandResult,
    EnvironmentSignature,
    PlatformResult,
    PlatformStatus,
)
from stsd.shared.execution import CheckResult, PerformanceMetrics
from stsd.shared.implementation import (
    K6_KIND,
    Implementation,
    K6Implementation,
    parse_k6_duration_seconds,
)

logger = logging.getLogger(__name__)

_OUTPUT_LIMIT = 20000
_ERROR_LIMIT = 2000
_SUMMARY_FILE = '_stsd_k6_summary.json'
_TREND_STATS = 'avg,min,med,p(90),p(95),p(99),max'
_DEFAULT_DOWNLOAD_VERSION = '0.54.0'
_DEFAULT_DOWNLOAD_BASE_URL = 'https://github.com/grafana/k6/releases/download'
_DOWNLOAD_LOCK = threading.Lock()

# k6 退出码：0 全部通过，99 至少一条 threshold 未达标，其余非 0 均视作执行出错。
_EXIT_STATUS: dict[int, PlatformStatus] = {
    0: 'passed',
    99: 'failed',
}


class K6Platform:
    kind = K6_KIND
    exclusive = True

    def __init__(
        self,
        *,
        k6_bin: str = 'k6',
        max_vus: int = 100,
        max_duration_seconds: float = 120.0,
        auto_download: bool = False,
        cache_dir: str | Path = '.stsd/tools/k6',
        download_base_url: str = _DEFAULT_DOWNLOAD_BASE_URL,
        downloader: Callable[[str], bytes] | None = None,
    ) -> None:
        self._k6_bin = k6_bin
        self._max_vus = max(1, max_vus)
        self._max_duration_seconds = max(1.0, max_duration_seconds)
        self._auto_download = auto_download
        self._cache_dir = Path(cache_dir)
        self._download_base_url = download_base_url.rstrip('/')
        self._downloader = downloader
        self._resolved_bins: dict[str, str] = {}

    def environment_signature(
        self, implementation: Implementation
    ) -> EnvironmentSignature:
        version = getattr(implementation, 'k6_version', '0.54')
        return EnvironmentSignature(
            kind=self.kind,
            runtime_version=str(version),
            dependencies=(),
        )

    def prepare(
        self, sandbox: Sandbox, implementation: Implementation
    ) -> None:
        version = _normalize_release_version(
            getattr(implementation, 'k6_version', _DEFAULT_DOWNLOAD_VERSION)
        )
        candidate = self._binary_for(implementation)
        if self._check_binary(sandbox, candidate):
            self._resolved_bins[version] = candidate
            return

        if self._auto_download:
            downloaded = self._ensure_downloaded(version)
            if self._check_binary(sandbox, str(downloaded)):
                self._resolved_bins[version] = str(downloaded)
                return
            raise EnvironmentBuildFailed(
                f'auto-downloaded k6 at {downloaded} failed version check'
            )

        raise EnvironmentBuildFailed(
            f'k6 runtime is not available ({candidate}); install k6, set '
            'STSD_K6_BIN, or enable STSD_K6_AUTO_DOWNLOAD=true'
        )

    def run(
        self,
        workspace: Workspace,
        implementation: Implementation,
        files: Mapping[str, str],
        bindings: Mapping[str, str],
        timeout: float,
    ) -> PlatformResult:
        if not isinstance(implementation, K6Implementation):
            raise TypeError(
                f'K6Platform expected K6Implementation, got {type(implementation).__name__}'
            )
        self._check_limits(implementation)

        for path, content in files.items():
            workspace.write_file(path, content)

        environment = {
            'K6_NO_USAGE_REPORT': 'true',
            **_binding_env(bindings),
        }
        command = [
            self._binary_for(implementation),
            'run',
            '--no-color',
            '--summary-export',
            _SUMMARY_FILE,
            '--summary-trend-stats',
            _TREND_STATS,
        ]
        if implementation.vus is not None:
            command.extend(['--vus', str(implementation.vus)])
        if implementation.duration is not None:
            command.extend(['--duration', implementation.duration])
        if implementation.iterations is not None:
            command.extend(['--iterations', str(implementation.iterations)])
        command.append(implementation.main_file)

        result = workspace.run(command, env=environment, timeout=timeout)
        if result.timed_out:
            raise ExecutionTimeout('k6 timed out' + _output_suffix(result))

        checks, perf_metrics = _read_summary(workspace)
        return PlatformResult(
            status=_EXIT_STATUS.get(result.exit_code, 'error'),
            output=_output(result),
            checks=checks,
            http_traces=(),
            perf_metrics=perf_metrics,
        )

    def _check_limits(self, implementation: K6Implementation) -> None:
        if implementation.vus is not None and implementation.vus > self._max_vus:
            raise ValueError(
                f'k6 vus ({implementation.vus}) exceeds platform limit ({self._max_vus})'
            )
        if implementation.duration is not None:
            seconds = parse_k6_duration_seconds(implementation.duration)
            if seconds > self._max_duration_seconds:
                raise ValueError(
                    f'k6 duration ({implementation.duration}) exceeds platform limit '
                    f'({self._max_duration_seconds:g}s)'
                )

    def _binary_for(self, implementation: Implementation) -> str:
        version = _normalize_release_version(
            getattr(implementation, 'k6_version', _DEFAULT_DOWNLOAD_VERSION)
        )
        if version in self._resolved_bins:
            return self._resolved_bins[version]
        if self._auto_download:
            cached = self._cached_binary_path(version)
            if cached.is_file():
                self._resolved_bins[version] = str(cached)
                return str(cached)
        return self._k6_bin

    def _check_binary(self, sandbox: Sandbox, binary: str) -> bool:
        try:
            result = sandbox.run([binary, 'version'], timeout=30.0)
        except Exception:  # noqa: BLE001 - 二进制不存在或不可执行时回落自动下载
            return False
        return not result.timed_out and result.exit_code == 0

    def _cached_binary_path(self, version: str) -> Path:
        exe_name = 'k6.exe' if sys.platform.startswith('win') else 'k6'
        return (self._cache_dir / f'v{version}' / exe_name).resolve()

    def _ensure_downloaded(self, version: str) -> Path:
        target = self._cached_binary_path(version)
        with _DOWNLOAD_LOCK:
            if target.is_file():
                return target
            os_name, arch_name, archive_ext, exe_name = _detect_host_target()
            url = (
                f'{self._download_base_url}/v{version}/'
                f'k6-v{version}-{os_name}-{arch_name}.{archive_ext}'
            )
            logger.info('auto-downloading k6 v%s from %s', version, url)
            try:
                archive_bytes = (
                    self._downloader(url)
                    if self._downloader is not None
                    else _download_bytes(url)
                )
                binary_bytes = _extract_k6_binary(
                    archive_bytes, archive_ext=archive_ext, exe_name=exe_name
                )
            except Exception as exc:
                raise EnvironmentBuildFailed(
                    f'failed to auto-download k6 v{version} from {url}: {exc}. '
                    'You can install k6 manually, set STSD_K6_BIN, or configure '
                    'a mirror via STSD_K6_DOWNLOAD_BASE_URL.'
                ) from exc

            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = target.with_name(f'.{target.name}.{os.getpid()}.tmp')
            try:
                tmp_path.write_bytes(binary_bytes)
                if not sys.platform.startswith('win'):
                    tmp_path.chmod(tmp_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                tmp_path.replace(target)
            finally:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
            logger.info('cached k6 binary at %s', target)
            return target


def _read_summary(
    workspace: Workspace,
) -> tuple[tuple[CheckResult, ...], PerformanceMetrics | None]:
    try:
        content = workspace.read_file(_SUMMARY_FILE)
    except Exception:  # noqa: BLE001 - 脚本语法错误或中断时可能无 summary 文件
        return (), None
    try:
        data = json.loads(content)
    except ValueError:
        return (), None
    if not isinstance(data, Mapping):
        return (), None
    return parse_k6_summary(data)


def parse_k6_summary(
    data: Mapping[str, Any],
) -> tuple[tuple[CheckResult, ...], PerformanceMetrics]:
    '''解析 k6 ``--summary-export`` JSON 为平台无关的 CheckResult 与聚合指标。'''

    metrics_map = data.get('metrics')
    metrics = metrics_map if isinstance(metrics_map, Mapping) else {}

    http_reqs = _metric_values(metrics, 'http_reqs')
    http_failed = _metric_values(metrics, 'http_req_failed')
    http_duration = _metric_values(metrics, 'http_req_duration')
    vus_max_metric = _metric_values(metrics, 'vus_max')
    vus_metric = _metric_values(metrics, 'vus')
    iterations_metric = _metric_values(metrics, 'iterations')
    data_received = _metric_values(metrics, 'data_received')
    data_sent = _metric_values(metrics, 'data_sent')
    checks_metric = _metric_values(metrics, 'checks')

    checks: list[CheckResult] = []
    thresholds_total = 0
    thresholds_failed = 0

    for metric_name, raw_metric in metrics.items():
        if not isinstance(raw_metric, Mapping):
            continue
        raw_thresholds = raw_metric.get('thresholds')
        if not isinstance(raw_thresholds, Mapping):
            continue
        values = _extract_values(raw_metric)
        for expr, outcome in raw_thresholds.items():
            thresholds_total += 1
            passed = _threshold_passed(outcome)
            if not passed:
                thresholds_failed += 1
            checks.append(
                CheckResult(
                    name=f'threshold:{metric_name} [{expr}]',
                    status='passed' if passed else 'failed',
                    duration_ms=0.0,
                    message=_format_metric_snapshot(values),
                )
            )

    root_group = data.get('root_group')
    if isinstance(root_group, Mapping):
        _collect_group_checks(root_group, '', checks)

    error_rate = _float(http_failed.get('rate'))
    if error_rate == 0.0 and 'value' in http_failed:
        error_rate = _float(http_failed.get('value'))
    failed_requests = _int(http_failed.get('passes'))
    if failed_requests == 0 and error_rate > 0 and _int(http_reqs.get('count')) > 0:
        failed_requests = round(_int(http_reqs.get('count')) * error_rate)

    vus_max = _int(vus_max_metric.get('max') or vus_max_metric.get('value'))
    if vus_max == 0:
        vus_max = _int(vus_metric.get('max') or vus_metric.get('value'))

    perf = PerformanceMetrics(
        tool='k6',
        requests_total=_int(http_reqs.get('count')),
        rps=round(_float(http_reqs.get('rate')), 2),
        error_rate=round(error_rate, 6),
        failed_requests=failed_requests,
        avg_ms=round(_float(http_duration.get('avg')), 2),
        min_ms=round(_float(http_duration.get('min')), 2),
        med_ms=round(_float(http_duration.get('med')), 2),
        p90_ms=round(_float(http_duration.get('p(90)')), 2),
        p95_ms=round(_float(http_duration.get('p(95)')), 2),
        p99_ms=round(_float(http_duration.get('p(99)')), 2),
        max_ms=round(_float(http_duration.get('max')), 2),
        vus_max=vus_max,
        iterations=_int(iterations_metric.get('count')),
        data_received_bytes=_int(data_received.get('count')),
        data_sent_bytes=_int(data_sent.get('count')),
        checks_passed=_int(checks_metric.get('passes')),
        checks_failed=_int(checks_metric.get('fails')),
        thresholds_total=thresholds_total,
        thresholds_failed=thresholds_failed,
    )
    return tuple(checks), perf


def _collect_group_checks(
    group: Mapping[str, Any], prefix: str, out: list[CheckResult]
) -> None:
    raw_checks = group.get('checks')
    items = (
        raw_checks.values()
        if isinstance(raw_checks, Mapping)
        else (raw_checks if isinstance(raw_checks, list) else ())
    )
    for item in items:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get('name') or 'unnamed')
        full_name = f'{prefix} / {name}' if prefix else name
        passes = _int(item.get('passes'))
        fails = _int(item.get('fails'))
        total = passes + fails
        rate = (passes / total * 100.0) if total > 0 else 100.0
        out.append(
            CheckResult(
                name=f'check:{full_name}',
                status='passed' if fails == 0 else 'failed',
                duration_ms=0.0,
                message=f'passes={passes}, fails={fails} ({rate:.1f}%)',
            )
        )

    raw_groups = group.get('groups')
    subgroups = (
        raw_groups.values()
        if isinstance(raw_groups, Mapping)
        else (raw_groups if isinstance(raw_groups, list) else ())
    )
    for sub in subgroups:
        if not isinstance(sub, Mapping):
            continue
        sub_name = str(sub.get('name') or '')
        next_prefix = (
            f'{prefix} / {sub_name}' if prefix and sub_name else (sub_name or prefix)
        )
        _collect_group_checks(sub, next_prefix, out)


def _extract_values(raw_metric: Mapping[str, Any]) -> Mapping[str, Any]:
    nested = raw_metric.get('values')
    if isinstance(nested, Mapping):
        return nested
    return raw_metric


def _metric_values(
    metrics: Mapping[str, Any], name: str
) -> Mapping[str, Any]:
    raw = metrics.get(name)
    if not isinstance(raw, Mapping):
        return {}
    return _extract_values(raw)


def _threshold_passed(outcome: object) -> bool:
    if isinstance(outcome, bool):
        # k6 --summary-export 输出的布尔值语义为「是否越界失败」：
        # False 表示通过，True 表示阈值被突破。
        return not outcome
    if isinstance(outcome, Mapping):
        if 'ok' in outcome:
            return bool(outcome['ok'])
        if 'passed' in outcome:
            return bool(outcome['passed'])
    return False


def _format_metric_snapshot(values: Mapping[str, Any]) -> str:
    keys = ('avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max', 'rate', 'count', 'value')
    parts = [
        f'{key}={_float(values[key]):.2f}'
        for key in keys
        if key in values and isinstance(values[key], (int, float))
    ]
    return ', '.join(parts)


def _float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(round(value))


def _output(result: CommandResult) -> str:
    text = '\n'.join(
        part.rstrip() for part in (result.stdout, result.stderr) if part
    )
    return text[-_OUTPUT_LIMIT:]


def _output_suffix(result: CommandResult) -> str:
    output = (result.stdout + result.stderr).strip()
    return f': {output[-_ERROR_LIMIT:]}' if output else ''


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


def _normalize_release_version(raw: str | None) -> str:
    cleaned = (raw or '').strip().lstrip('vV')
    if not cleaned or cleaned in ('*', 'latest'):
        return _DEFAULT_DOWNLOAD_VERSION
    match = re.match(r'^(\d+)\.(\d+)(?:\.(\d+))?', cleaned)
    if not match:
        return _DEFAULT_DOWNLOAD_VERSION
    major, minor, patch = match.groups()
    return f'{major}.{minor}.{patch or "0"}'


def _detect_host_target() -> tuple[str, str, str, str]:
    if sys.platform.startswith('win'):
        os_name, archive_ext, exe_name = 'windows', 'zip', 'k6.exe'
    elif sys.platform == 'darwin':
        os_name, archive_ext, exe_name = 'macos', 'zip', 'k6'
    elif sys.platform.startswith('linux'):
        os_name, archive_ext, exe_name = 'linux', 'tar.gz', 'k6'
    else:
        raise RuntimeError(f'unsupported OS for k6 auto-download: {sys.platform}')

    machine = std_platform.machine().lower()
    if machine in ('amd64', 'x86_64', 'x64'):
        arch_name = 'amd64'
    elif machine in ('arm64', 'aarch64'):
        arch_name = 'arm64'
    else:
        raise RuntimeError(f'unsupported CPU architecture for k6 auto-download: {machine}')

    return os_name, arch_name, archive_ext, exe_name


def _download_bytes(url: str) -> bytes:
    timeout = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
    with httpx.Client(follow_redirects=True, timeout=timeout) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content


def _extract_k6_binary(
    archive_bytes: bytes, *, archive_ext: str, exe_name: str
) -> bytes:
    target_lower = exe_name.lower()
    if archive_ext == 'zip':
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            for info in zf.infolist():
                if not info.is_dir() and Path(info.filename).name.lower() == target_lower:
                    return zf.read(info)
    elif archive_ext == 'tar.gz':
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode='r:gz') as tf:
            for member in tf.getmembers():
                if member.isfile() and Path(member.name).name.lower() == target_lower:
                    extracted = tf.extractfile(member)
                    if extracted is not None:
                        return extracted.read()
    else:
        raise RuntimeError(f'unsupported k6 archive format: {archive_ext}')
    raise RuntimeError(f'k6 executable {exe_name!r} not found in downloaded archive')
