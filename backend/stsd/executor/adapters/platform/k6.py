'''k6 性能测试平台适配器。

通过 ``k6 run --summary-export`` 执行性能脚本并收集确定性指标与阈值结果：
- 退出码 0 表示脚本执行完成且所有阈值通过（passed）；
- 退出码 99 表示至少一条阈值未达标（failed）；
- 其余非 0 退出码表示脚本语法、配置或运行时出错（error）。

性能测试会发出大量请求，因此不记录全量 ``http_traces``，只交付聚合指标
``perf_metrics`` 以及阈值/check 映射后的 ``checks``。
'''

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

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

_OUTPUT_LIMIT = 20000
_ERROR_LIMIT = 2000
_SUMMARY_FILE = '_stsd_k6_summary.json'
_TREND_STATS = 'avg,min,med,p(90),p(95),p(99),max'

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
    ) -> None:
        self._k6_bin = k6_bin
        self._max_vus = max(1, max_vus)
        self._max_duration_seconds = max(1.0, max_duration_seconds)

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
        try:
            result = sandbox.run([self._k6_bin, 'version'], timeout=30.0)
        except Exception as exc:
            raise EnvironmentBuildFailed(
                f'k6 runtime is not available ({self._k6_bin}): {exc}'
            ) from exc
        if result.timed_out or result.exit_code != 0:
            raise EnvironmentBuildFailed(
                f'k6 runtime check failed ({self._k6_bin})'
                + _output_suffix(result)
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
            self._k6_bin,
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
        return outcome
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
