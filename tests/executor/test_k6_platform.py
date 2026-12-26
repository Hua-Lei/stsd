"""k6 性能测试平台适配、实现声明、结果持久化与对比单元测试。"""

from __future__ import annotations

import io
import json
import sys
import tarfile
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from stsd.agent.tools.writes import prepare_write_arguments
from stsd.executor.adapters.platform import K6Platform, default_platforms
from stsd.executor.adapters.platform.k6 import _SUMMARY_FILE, parse_k6_summary
from stsd.executor.adapters.sandbox.docker import DockerSandboxFactory
from stsd.executor.errors import EnvironmentBuildFailed, ExecutionTimeout
from stsd.executor.records import CommandResult, EnvironmentSignature
from stsd.shared.execution import PerformanceMetrics, RevisionResult
from stsd.shared.implementation import (
    InvalidImplementation,
    K6Implementation,
    package_from_files,
    parse_implementation,
    parse_k6_duration_seconds,
)
from stsd.task.results import (
    CompareRuns,
    GetRun,
    RecordTaskResults,
    build_results_app,
)
from stsd.task.results.adapters import orm as results_orm


SAMPLE_SUMMARY: dict[str, Any] = {
    'root_group': {
        'name': '',
        'path': '',
        'id': 'root',
        'groups': [
            {
                'name': 'orders',
                'checks': [
                    {'name': 'status is 200', 'passes': 198, 'fails': 2},
                ],
                'groups': [],
            }
        ],
        'checks': [
            {'name': 'has json body', 'passes': 200, 'fails': 0},
        ],
    },
    'metrics': {
        'http_reqs': {
            'type': 'counter',
            'values': {'count': 200, 'rate': 20.5},
        },
        'http_req_failed': {
            'type': 'rate',
            'values': {'rate': 0.01, 'passes': 2, 'fails': 198},
            'thresholds': {'rate<0.05': {'ok': True}},
        },
        'http_req_duration': {
            'type': 'trend',
            'values': {
                'avg': 42.3,
                'min': 10.1,
                'med': 38.0,
                'p(90)': 75.4,
                'p(95)': 92.6,
                'p(99)': 140.2,
                'max': 210.5,
            },
            'thresholds': {
                'p(95)<100': {'ok': True},
                'p(99)<120': {'ok': False},
            },
        },
        'vus_max': {'type': 'gauge', 'values': {'value': 10, 'min': 10, 'max': 10}},
        'iterations': {'type': 'counter', 'values': {'count': 200, 'rate': 20.5}},
        'data_received': {'type': 'counter', 'values': {'count': 102400}},
        'data_sent': {'type': 'counter', 'values': {'count': 20480}},
        'checks': {'type': 'rate', 'values': {'rate': 0.995, 'passes': 398, 'fails': 2}},
    },
}


class FakeWorkspace:
    def __init__(
        self,
        command_result: CommandResult,
        *,
        summary_payload: dict[str, Any] | None = None,
    ) -> None:
        self._result = command_result
        self._summary_payload = summary_payload
        self.files: dict[str, str] = {}
        self.last_argv: list[str] = []
        self.last_env: dict[str, str] = {}
        self.last_timeout: float | None = None

    def write_file(self, path: str, content: str) -> None:
        self.files[path] = content

    def read_file(self, path: str) -> str:
        if path in self.files:
            return self.files[path]
        raise FileNotFoundError(path)

    def run(
        self,
        argv,
        *,
        env=None,
        timeout=None,
    ) -> CommandResult:
        self.last_argv = list(argv)
        self.last_env = dict(env or {})
        self.last_timeout = timeout
        if self._summary_payload is not None:
            self.files[_SUMMARY_FILE] = json.dumps(self._summary_payload)
        return self._result

    def cleanup(self) -> None:
        return None


class FakeSandbox:
    def __init__(self, version_result: CommandResult) -> None:
        self._version_result = version_result
        self.last_argv: list[str] = []

    def write_file(self, path: str, content: str) -> None:
        return None

    def read_file(self, path: str) -> str:
        raise FileNotFoundError(path)

    def run(self, argv, *, env=None, timeout=None) -> CommandResult:
        self.last_argv = list(argv)
        return self._version_result

    def new_workspace(self, name: str):
        raise NotImplementedError

    @contextmanager
    def workspace(self, name: str):
        yield FakeWorkspace(self._version_result)

    @property
    def is_healthy(self) -> bool:
        return True

    def close(self) -> None:
        return None


class K6ImplementationTests(unittest.TestCase):
    def test_parse_and_round_trip(self) -> None:
        files = {'load_test.js': 'import http from "k6/http"; export default function() {}'}
        impl = K6Implementation(
            source=package_from_files(files),
            main_file='load_test.js',
            k6_version='0.54',
            vus=20,
            duration='15s',
        )
        raw = impl.to_dict()
        self.assertEqual(raw['kind'], 'k6')
        self.assertEqual(raw['requirements'], {'k6_version': '0.54'})
        self.assertEqual(
            raw['runtime_spec'],
            {'main_file': 'load_test.js', 'vus': 20, 'duration': '15s'},
        )
        parsed = parse_implementation(raw)
        self.assertEqual(parsed, impl)

    def test_duration_parsing_and_validation(self) -> None:
        self.assertAlmostEqual(parse_k6_duration_seconds('500ms'), 0.5)
        self.assertAlmostEqual(parse_k6_duration_seconds('1m30s'), 90.0)
        with self.assertRaises(InvalidImplementation):
            parse_k6_duration_seconds('10x')
        with self.assertRaises(InvalidImplementation):
            parse_k6_duration_seconds('0s')

    def test_agent_set_implementation_accepts_k6(self) -> None:
        files = {'load.js': 'export default function () {}'}
        payload = prepare_write_arguments(
            'set_implementation',
            {
                'testpoint_id': 'tp-1',
                'revision_ver': 1,
                'implementation': {
                    'kind': 'k6',
                    'requirements': {'k6_version': '0.54'},
                    'runtime_spec': {
                        'main_file': 'load.js',
                        'vus': 10,
                        'duration': '10s',
                    },
                },
                'files': files,
            },
        )
        self.assertEqual(payload['implementation']['kind'], 'k6')
        self.assertEqual(payload['implementation']['runtime_spec']['vus'], 10)


class K6PlatformTests(unittest.TestCase):
    def _make_impl(
        self,
        *,
        vus: int | None = 10,
        duration: str | None = '10s',
        iterations: int | None = None,
    ) -> tuple[K6Implementation, dict[str, str]]:
        files = {'load.js': 'export default function() {}'}
        impl = K6Implementation(
            source=package_from_files(files),
            main_file='load.js',
            vus=vus,
            duration=duration,
            iterations=iterations,
        )
        return impl, files

    def test_prepare_checks_k6_binary(self) -> None:
        platform = K6Platform(k6_bin='k6')
        impl, _ = self._make_impl()
        ok_sandbox = FakeSandbox(CommandResult(0, 'k6 v0.54.0', ''))
        platform.prepare(ok_sandbox, impl)
        self.assertEqual(ok_sandbox.last_argv, ['k6', 'version'])

        bad_sandbox = FakeSandbox(CommandResult(127, '', 'k6: not found'))
        with self.assertRaises(EnvironmentBuildFailed):
            platform.prepare(bad_sandbox, impl)

    def test_run_parses_summary_and_exit_codes(self) -> None:
        platform = K6Platform(k6_bin='k6', max_vus=50, max_duration_seconds=60.0)
        impl, files = self._make_impl(vus=10, duration='10s')

        ws = FakeWorkspace(
            CommandResult(99, 'thresholds crossed', ''),
            summary_payload=SAMPLE_SUMMARY,
        )
        res = platform.run(
            ws,
            impl,
            files,
            {'base_url': 'http://localhost:8000', 'STSD_AUTH_USER_TOKEN': 'tok'},
            timeout=30.0,
        )
        self.assertEqual(res.status, 'failed')
        self.assertEqual(res.http_traces, ())
        self.assertEqual(ws.last_env['STSD_BASE_URL'], 'http://localhost:8000')
        self.assertEqual(ws.last_env['STSD_AUTH_USER_TOKEN'], 'tok')
        self.assertIn('--vus', ws.last_argv)
        self.assertIn('--duration', ws.last_argv)
        self.assertIsNotNone(res.perf_metrics)
        assert res.perf_metrics is not None
        self.assertEqual(res.perf_metrics.requests_total, 200)
        self.assertAlmostEqual(res.perf_metrics.rps, 20.5)
        self.assertAlmostEqual(res.perf_metrics.p95_ms, 92.6)
        self.assertAlmostEqual(res.perf_metrics.p99_ms, 140.2)
        self.assertEqual(res.perf_metrics.thresholds_total, 3)
        self.assertEqual(res.perf_metrics.thresholds_failed, 1)
        check_names = {c.name for c in res.checks}
        self.assertIn('threshold:http_req_duration [p(99)<120]', check_names)
        self.assertIn('check:orders / status is 200', check_names)

    def test_limits_and_timeout(self) -> None:
        platform = K6Platform(k6_bin='k6', max_vus=20, max_duration_seconds=30.0)
        too_many_vus, files = self._make_impl(vus=50, duration='10s')
        with self.assertRaises(ValueError):
            platform.run(
                FakeWorkspace(CommandResult(0, '', '')),
                too_many_vus,
                files,
                {'base_url': 'http://localhost:8000'},
                timeout=30.0,
            )

        too_long, files = self._make_impl(vus=5, duration='2m')
        with self.assertRaises(ValueError):
            platform.run(
                FakeWorkspace(CommandResult(0, '', '')),
                too_long,
                files,
                {'base_url': 'http://localhost:8000'},
                timeout=30.0,
            )

        impl, files = self._make_impl(vus=5, duration='5s')
        with self.assertRaises(ExecutionTimeout):
            platform.run(
                FakeWorkspace(CommandResult(-1, '', '', timed_out=True)),
                impl,
                files,
                {'base_url': 'http://localhost:8000'},
                timeout=5.0,
            )

    def test_default_platforms_and_docker_image_mapping(self) -> None:
        kinds = {p.kind for p in default_platforms(runtime='local')}
        self.assertEqual(kinds, {'pytest', 'k6'})
        factory = DockerSandboxFactory(client=object(), k6_image='grafana/k6')  # type: ignore[arg-type]
        self.assertEqual(
            factory._image_for(EnvironmentSignature('k6', '0.54', ())),
            'grafana/k6:0.54',
        )
        self.assertEqual(
            factory._image_for(EnvironmentSignature('k6', 'latest', ())),
            'grafana/k6:latest',
        )

    def test_auto_download_caches_and_reuses_binary(self) -> None:
        impl, _ = self._make_impl()
        downloads: list[str] = []

        def fake_downloader(url: str) -> bytes:
            downloads.append(url)
            buf = io.BytesIO()
            if url.endswith('.zip'):
                exe = 'k6.exe' if sys.platform.startswith('win') else 'k6'
                with zipfile.ZipFile(buf, 'w') as zf:
                    zf.writestr(f'k6-v0.54.0/{exe}', b'fake-k6-binary')
            else:
                with tarfile.open(fileobj=buf, mode='w:gz') as tf:
                    payload = b'fake-k6-binary'
                    info = tarfile.TarInfo(name='k6-v0.54.0/k6')
                    info.size = len(payload)
                    tf.addfile(info, io.BytesIO(payload))
            return buf.getvalue()

        class ConditionalSandbox(FakeSandbox):
            def run(self, argv, *, env=None, timeout=None) -> CommandResult:
                self.last_argv = list(argv)
                if argv[0] == 'k6':
                    return CommandResult(127, '', 'k6: not found')
                if Path(argv[0]).is_file():
                    return CommandResult(0, 'k6 v0.54.0', '')
                return CommandResult(127, '', 'missing')

        with tempfile.TemporaryDirectory() as tmp:
            platform = K6Platform(
                k6_bin='k6',
                auto_download=True,
                cache_dir=Path(tmp) / 'k6-cache',
                download_base_url='https://mirror.example/k6',
                downloader=fake_downloader,
            )
            sandbox = ConditionalSandbox(CommandResult(0, '', ''))
            platform.prepare(sandbox, impl)
            self.assertEqual(len(downloads), 1)
            self.assertTrue(downloads[0].startswith('https://mirror.example/k6/v0.54.0/k6-v0.54.0-'))
            resolved_bin = platform._binary_for(impl)
            self.assertTrue(Path(resolved_bin).is_file())
            self.assertEqual(sandbox.last_argv[0], resolved_bin)

            # 第二次 prepare 直接命中本地缓存，不再重复下载
            platform.prepare(sandbox, impl)
            self.assertEqual(len(downloads), 1)

    def test_boolean_summary_export_thresholds(self) -> None:
        # k6 --summary-export 中 bool 值为 True 表示越界失败、False 表示通过
        data = {
            'metrics': {
                'http_req_failed': {
                    'values': {'rate': 0.0, 'passes': 0, 'fails': 100},
                    'thresholds': {'rate<0.02': False},
                },
                'http_req_duration{name:runs-list}': {
                    'values': {'p(95)': 1300.97, 'avg': 367.2},
                    'thresholds': {'p(95)<1000': True},
                },
            }
        }
        checks, perf = parse_k6_summary(data)
        by_name = {c.name: c.status for c in checks}
        self.assertEqual(by_name['threshold:http_req_failed [rate<0.02]'], 'passed')
        self.assertEqual(
            by_name['threshold:http_req_duration{name:runs-list} [p(95)<1000]'],
            'failed',
        )
        self.assertEqual(perf.thresholds_total, 2)
        self.assertEqual(perf.thresholds_failed, 1)


class ResultsPerfMetricsTests(unittest.TestCase):
    def test_persist_and_compare_perf_metrics(self) -> None:
        engine = create_engine('sqlite://')
        results_orm.start_mappers()
        results_orm.metadata.create_all(engine)
        results_orm.upgrade_schema(engine)
        app = build_results_app(sessionmaker(bind=engine, expire_on_commit=False))

        _, base_perf = parse_k6_summary(SAMPLE_SUMMARY)
        improved_perf = PerformanceMetrics(
            tool='k6',
            requests_total=250,
            rps=25.62,
            error_rate=0.0,
            failed_requests=0,
            avg_ms=30.0,
            min_ms=8.0,
            med_ms=28.0,
            p90_ms=55.0,
            p95_ms=74.08,
            p99_ms=112.16,
            max_ms=160.0,
            vus_max=10,
            iterations=250,
        )
        app.record_task_results(
            RecordTaskResults(
                task_id='task-1',
                run_id='run-base',
                results=(
                    RevisionResult(
                        testpoint_id='tp-perf',
                        revision_ver=1,
                        status='failed',
                        output='threshold failed',
                        duration_ms=10000.0,
                        perf_metrics=base_perf,
                    ),
                ),
            )
        )
        app.record_task_results(
            RecordTaskResults(
                task_id='task-1',
                run_id='run-target',
                results=(
                    RevisionResult(
                        testpoint_id='tp-perf',
                        revision_ver=1,
                        status='passed',
                        output='ok',
                        duration_ms=10000.0,
                        perf_metrics=improved_perf,
                    ),
                ),
            )
        )

        fetched = app.get_run(GetRun(run_id='run-base'))
        self.assertIsNotNone(fetched.results[0].perf_metrics)
        assert fetched.results[0].perf_metrics is not None
        self.assertAlmostEqual(fetched.results[0].perf_metrics.p95_ms, 92.6)

        diff = app.compare_runs(
            CompareRuns(base_run_id='run-base', target_run_id='run-target')
        )
        self.assertEqual(diff.items[0].change, 'fixed')
        self.assertIsNotNone(diff.items[0].perf_diff)
        assert diff.items[0].perf_diff is not None
        self.assertAlmostEqual(diff.items[0].perf_diff.rps_delta_pct, 24.98)
        self.assertAlmostEqual(diff.items[0].perf_diff.p95_ms_delta_pct, -20.0)
        self.assertAlmostEqual(diff.items[0].perf_diff.error_rate_delta, -0.01)


if __name__ == '__main__':
    unittest.main()
