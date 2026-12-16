'''HTTP 交互与修订结果结构化分类 + Windows 超时沙箱安全性测试。'''

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text

from stsd.bootstrap import reset_mappers, start_mappers
from stsd.config import get_engine, get_session_factory
from stsd.executor import RevisionRunner
from stsd.executor.adapters.platform import PytestPlatform
from stsd.executor.adapters.sandbox import LocalSandboxFactory
from stsd.executor.records import RevisionInput
from stsd.shared.execution import (
    CheckResult,
    HttpTrace,
    RevisionResult,
    classify_http_trace,
    classify_revision_outcome,
    summarize_outcome_reason,
)
from stsd.shared.implementation import parse_implementation
from stsd.task.results import (
    GetRevisionTraces,
    GetRun,
    ListRuns,
    RecordTaskResults,
    build_results_app,
)
from stsd.task.results.adapters import orm as results_orm


def _trace(
    *,
    check_name: str = 'test_api',
    phase: str = '',
    method: str = 'GET',
    url: str = 'http://example.test/api/items',
    status_code: int | None = None,
    response_body: str = '',
    error: str = '',
) -> HttpTrace:
    return HttpTrace(
        check_name=check_name,
        method=method,
        url=url,
        request_headers={},
        request_body='',
        status_code=status_code,
        response_headers={},
        response_body=response_body,
        duration_ms=12.5,
        error=error,
        phase=phase,  # type: ignore[arg-type]
    )


class OutcomeClassificationUnitTest(unittest.TestCase):
    def test_classify_http_trace_variants(self) -> None:
        self.assertEqual(classify_http_trace(200), 'business_success')
        self.assertEqual(classify_http_trace(201), 'business_success')
        self.assertEqual(classify_http_trace(302), 'business_success')
        self.assertEqual(classify_http_trace(400), 'business_rejected')
        self.assertEqual(classify_http_trace(401), 'business_rejected')
        self.assertEqual(classify_http_trace(403), 'business_rejected')
        self.assertEqual(classify_http_trace(404), 'business_rejected')
        self.assertEqual(classify_http_trace(500), 'business_rejected')
        self.assertEqual(classify_http_trace(502), 'connection_error')
        self.assertEqual(classify_http_trace(503), 'connection_error')
        self.assertEqual(classify_http_trace(504), 'timeout')

        # 保守 HTTP-200 JSON 业务拒绝识别：标准 REST 商品 code 不误伤，明确拒绝信封可识别
        self.assertEqual(
            classify_http_trace(
                200, response_body='{"code": "SKU-001", "name": "Book"}'
            ),
            'business_success',
        )
        self.assertEqual(
            classify_http_trace(
                200, response_body='{"ok": false, "error": "余额不足"}'
            ),
            'business_rejected',
        )
        self.assertEqual(
            classify_http_trace(200, response_body='{"success": false}'),
            'business_rejected',
        )
        self.assertEqual(
            classify_http_trace(
                200, response_body='{"code": 40001, "errmsg": "库存不足"}'
            ),
            'business_rejected',
        )
        self.assertEqual(
            classify_http_trace(
                200, response_body='{"code": 0, "errmsg": ""}'
            ),
            'business_success',
        )

        self.assertEqual(
            classify_http_trace(None, 'ReadTimeout: timed out reading response'),
            'timeout',
        )
        self.assertEqual(
            classify_http_trace(None, 'ConnectTimeout: timed out'),
            'timeout',
        )
        self.assertEqual(
            classify_http_trace(None, 'ConnectError: [Errno 111] Connection refused'),
            'connection_error',
        )
        self.assertEqual(
            classify_http_trace(None, 'NameResolutionError: nodename nor servname'),
            'connection_error',
        )
        self.assertEqual(
            classify_http_trace(None, 'SSLError: certificate verify failed'),
            'connection_error',
        )
        self.assertEqual(classify_http_trace(None, ''), 'unknown')

    def test_http_trace_from_dict_legacy_auto_classifies(self) -> None:
        legacy_ok = HttpTrace.from_dict(
            {
                'method': 'POST',
                'url': 'http://example.test/orders',
                'status_code': 201,
            }
        )
        self.assertEqual(legacy_ok.outcome, 'business_success')

        legacy_err = HttpTrace.from_dict(
            {
                'method': 'GET',
                'url': 'http://example.test/orders',
                'status_code': None,
                'error': 'ConnectionRefusedError: refused',
            }
        )
        self.assertEqual(legacy_err.outcome, 'connection_error')

    def test_classify_revision_outcome_all_branches(self) -> None:
        # 1. 正常 200 通过 -> business_success
        self.assertEqual(
            classify_revision_outcome(
                'passed',
                http_traces=(_trace(status_code=200),),
            ),
            'business_success',
        )
        # 2. 权限/异常用例断言 403 通过 -> business_rejected
        self.assertEqual(
            classify_revision_outcome(
                'passed',
                http_traces=(
                    _trace(check_name='', status_code=200),  # setup 登录成功
                    _trace(check_name='test_forbidden', status_code=403),
                ),
            ),
            'business_rejected',
        )
        # 3. 期望 200 但服务端返回 400/500 导致断言失败 -> business_rejected
        self.assertEqual(
            classify_revision_outcome(
                'failed',
                checks=(
                    CheckResult(
                        name='test_create',
                        status='failed',
                        message='assert 500 == 201',
                    ),
                ),
                http_traces=(_trace(status_code=500),),
            ),
            'business_rejected',
        )
        # 4. 收到 200 但业务字段校验失败 -> assertion_failed
        self.assertEqual(
            classify_revision_outcome(
                'failed',
                checks=(
                    CheckResult(
                        name='test_fields',
                        status='failed',
                        message='assert data["amount"] == 100',
                    ),
                ),
                http_traces=(_trace(status_code=200),),
            ),
            'assertion_failed',
        )
        # 5. 超时（从 trace / output / timed_out 都能识别）
        self.assertEqual(
            classify_revision_outcome(
                'failed',
                http_traces=(_trace(error='ReadTimeout: read operation timed out'),),
            ),
            'timeout',
        )
        self.assertEqual(
            classify_revision_outcome(
                'error',
                output='pytest timed out',
            ),
            'timeout',
        )
        # 6. 连接失败（从 trace / output 都能识别）
        self.assertEqual(
            classify_revision_outcome(
                'failed',
                http_traces=(_trace(error='ConnectError: Connection refused'),),
            ),
            'connection_error',
        )
        self.assertEqual(
            classify_revision_outcome(
                'error',
                output='httpx.ConnectError: All connection attempts failed',
            ),
            'connection_error',
        )
        # 7. 纯脚本错误 -> execution_error；未运行 -> not_run
        self.assertEqual(
            classify_revision_outcome('error', output='SyntaxError: invalid syntax'),
            'execution_error',
        )
        self.assertEqual(
            classify_revision_outcome('not_run', output='sandbox unavailable'),
            'not_run',
        )

    def test_phase_isolation_and_outcome_reason_summary(self) -> None:
        traces = (
            _trace(
                check_name='test_forbidden',
                phase='setup',
                method='POST',
                url='http://example.test/api/login',
                status_code=200,
            ),
            _trace(
                check_name='test_forbidden',
                phase='call',
                method='DELETE',
                url='http://example.test/api/admin/orders/1',
                status_code=403,
            ),
            _trace(
                check_name='test_forbidden',
                phase='teardown',
                method='DELETE',
                url='http://example.test/api/tmp/user',
                status_code=200,
            ),
        )
        kind = classify_revision_outcome('passed', http_traces=traces)
        self.assertEqual(kind, 'business_rejected')
        reason = summarize_outcome_reason(
            kind, status='passed', http_traces=traces
        )
        self.assertIn('DELETE /api/admin/orders/1', reason)
        self.assertIn('403', reason)
        self.assertNotIn('/api/tmp/user', reason)

        json_reason = summarize_outcome_reason(
            'business_rejected',
            status='passed',
            http_traces=(
                _trace(
                    phase='call',
                    method='POST',
                    url='http://example.test/api/pay',
                    status_code=200,
                    response_body='{"code": 40001, "errmsg": "余额不足"}',
                ),
            ),
        )
        self.assertIn('POST /api/pay', json_reason)
        self.assertIn('余额不足', json_reason)


class LocalSandboxTimeoutAndResultsTest(unittest.TestCase):
    def tearDown(self) -> None:
        reset_mappers()

    def test_pytest_plugin_records_setup_call_teardown_phases(self) -> None:
        script = '''
import os
import pytest
import requests
from requests.adapters import HTTPAdapter

def _fake_response(request, status_code, body):
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = body
    resp.headers["Content-Type"] = "application/json"
    resp.url = request.url
    resp.request = request
    return resp

@pytest.fixture
def prepared(monkeypatch):
    def fake_adapter_send(self, request, **kwargs):
        url = str(request.url)
        if url.endswith("/setup"):
            return _fake_response(request, 201, b'{"id": 1}')
        if url.endswith("/admin"):
            return _fake_response(request, 403, b'{"error": "forbidden"}')
        return _fake_response(request, 200, b'{"cleaned": true}')

    monkeypatch.setattr(HTTPAdapter, "send", fake_adapter_send)
    base = os.environ["STSD_BASE_URL"]
    assert requests.post(base + "/setup").status_code == 201
    yield base
    assert requests.delete(base + "/cleanup").status_code == 200

def test_admin_forbidden(prepared):
    resp = requests.delete(prepared + "/admin")
    assert resp.status_code == 403
'''
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runner = RevisionRunner(
                LocalSandboxFactory(base / 'work'),
                PytestPlatform(python=sys.executable),
                revision_timeout=30.0,
            )
            impl = parse_implementation(
                {
                    'kind': 'pytest',
                    'requirements': {'python_version': '3.14', 'pip': []},
                    'runtime_spec': {'main_file': 'test_phases.py'},
                    'inputs': ['base_url'],
                    'source': {
                        'files': [
                            {
                                'path': 'test_phases.py',
                                'content_hash': 'sha256:' + '0' * 64,
                            }
                        ]
                    },
                }
            )
            outcome = runner.run_one(
                RevisionInput(
                    testpoint_id='tp_phases',
                    revision_ver=1,
                    implementation=impl,
                    files={'test_phases.py': script},
                    bindings={
                        'base_url': 'http://example.test',
                        'run_id': 'run_ph',
                        'test_prefix': 'stsd_ph',
                    },
                )
            )
            self.assertEqual(outcome.status, 'passed')
            self.assertEqual(
                [trace.phase for trace in outcome.http_traces],
                ['setup', 'call', 'teardown'],
            )
            self.assertEqual(outcome.outcome_kind, 'business_rejected')
            self.assertIn('DELETE /admin', outcome.outcome_reason)
            self.assertIn('403', outcome.outcome_reason)

    def test_runner_timeout_safe_on_current_platform(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runner = RevisionRunner(
                LocalSandboxFactory(base / 'work'),
                PytestPlatform(python=sys.executable),
                revision_timeout=0.35,
            )
            impl = parse_implementation(
                {
                    'kind': 'pytest',
                    'requirements': {'python_version': '3.14', 'pip': []},
                    'runtime_spec': {'main_file': 'test_timeout.py'},
                    'inputs': ['base_url'],
                    'source': {
                        'files': [
                            {
                                'path': 'test_timeout.py',
                                'content_hash': 'sha256:' + '0' * 64,
                            }
                        ]
                    },
                }
            )
            outcome = runner.run_one(
                RevisionInput(
                    testpoint_id='tp_timeout',
                    revision_ver=1,
                    implementation=impl,
                    files={
                        'test_timeout.py': (
                            'import time\n'
                            'def test_hang():\n'
                            '    time.sleep(5)\n'
                        )
                    },
                    bindings={
                        'base_url': 'http://127.0.0.1:9',
                        'run_id': 'run_to',
                        'test_prefix': 'stsd_to',
                    },
                )
            )
            self.assertEqual(outcome.status, 'error')
            self.assertEqual(outcome.outcome_kind, 'timeout')
            self.assertIn('timed out', outcome.output.lower())

    def test_results_persist_outcome_kind_counts_and_legacy_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / 'results.db'
            engine = get_engine(f'sqlite:///{db_path}')
            try:
                start_mappers()
                results_orm.metadata.create_all(engine)
                results_app = build_results_app(get_session_factory(engine))

                run_view = results_app.record_task_results(
                    RecordTaskResults(
                        run_id='run-1',
                        task_id='task-1',
                        task_name='回归任务',
                        project_version='v1.0',
                        results=(
                            RevisionResult(
                                testpoint_id='tp-ok',
                                revision_ver=1,
                                status='passed',
                                output='ok',
                                duration_ms=10.0,
                                http_traces=(_trace(status_code=200),),
                            ),
                            RevisionResult(
                                testpoint_id='tp-perm',
                                revision_ver=1,
                                status='passed',
                                output='ok 403',
                                duration_ms=12.0,
                                http_traces=(
                                    _trace(check_name='test_403', status_code=403),
                                ),
                            ),
                            RevisionResult(
                                testpoint_id='tp-timeout',
                                revision_ver=1,
                                status='error',
                                output='pytest timed out',
                                duration_ms=600.0,
                                http_traces=(
                                    _trace(error='ReadTimeout: read timed out'),
                                ),
                            ),
                            RevisionResult(
                                testpoint_id='tp-conn',
                                revision_ver=1,
                                status='failed',
                                output='ConnectError',
                                duration_ms=15.0,
                                http_traces=(
                                    _trace(error='ConnectError: Connection refused'),
                                ),
                            ),
                        ),
                    )
                )

                self.assertEqual(
                    run_view.counts,
                    {'total': 4, 'passed': 2, 'failed': 1, 'error': 1, 'not_run': 0},
                )
                self.assertEqual(
                    run_view.outcome_counts,
                    {
                        'business_success': 1,
                        'business_rejected': 1,
                        'timeout': 1,
                        'connection_error': 1,
                        'assertion_failed': 0,
                        'execution_error': 0,
                        'not_run': 0,
                    },
                )
                fetched = results_app.get_run(GetRun(run_id='run-1'))
                kinds = {item.testpoint_id: item.outcome_kind for item in fetched.results}
                reasons = {item.testpoint_id: item.outcome_reason for item in fetched.results}
                self.assertEqual(
                    kinds,
                    {
                        'tp-ok': 'business_success',
                        'tp-perm': 'business_rejected',
                        'tp-timeout': 'timeout',
                        'tp-conn': 'connection_error',
                    },
                )
                self.assertIn('403', reasons['tp-perm'])
                self.assertIn('ReadTimeout', reasons['tp-timeout'])
                self.assertIn('Connection refused', reasons['tp-conn'])
                summaries = results_app.list_runs(ListRuns(task_id='task-1'))
                self.assertEqual(summaries[0].outcome_counts['timeout'], 1)
                traces = results_app.get_revision_traces(
                    GetRevisionTraces(
                        run_id='run-1',
                        testpoint_id='tp-conn',
                        revision_ver=1,
                    )
                )
                self.assertEqual(traces[0].outcome, 'connection_error')
            finally:
                engine.dispose()

            # 验证旧库无 outcome_kind 列时 upgrade_schema 幂等升级
            legacy_engine = get_engine(f'sqlite:///{Path(tmp) / "legacy_res.db"}')
            try:
                with legacy_engine.begin() as conn:
                    conn.execute(
                        text(
                            'CREATE TABLE runs ('
                            'run_id VARCHAR PRIMARY KEY, '
                            'task_id VARCHAR NOT NULL, '
                            'task_name VARCHAR NOT NULL, '
                            'project_version VARCHAR NOT NULL, '
                            'received_at DATETIME NOT NULL)'
                        )
                    )
                    conn.execute(
                        text(
                            'CREATE TABLE run_results ('
                            'run_id VARCHAR NOT NULL, '
                            'position INTEGER NOT NULL, '
                            'testpoint_id VARCHAR NOT NULL, '
                            'revision_ver INTEGER NOT NULL, '
                            'testpoint_name VARCHAR NOT NULL, '
                            'status VARCHAR NOT NULL, '
                            'output TEXT NOT NULL, '
                            'duration_ms FLOAT NOT NULL, '
                            'PRIMARY KEY (run_id, testpoint_id, revision_ver))'
                        )
                    )
                results_orm.upgrade_schema(legacy_engine)
                results_orm.upgrade_schema(legacy_engine)
                with legacy_engine.connect() as conn:
                    cols = {
                        row[1]
                        for row in conn.execute(
                            text('PRAGMA table_info(run_results)')
                        )
                    }
                self.assertIn('outcome_kind', cols)
                self.assertIn('outcome_reason', cols)
                self.assertIn('checks_json', cols)
                self.assertIn('trace_count', cols)
            finally:
                legacy_engine.dispose()


if __name__ == '__main__':
    unittest.main()
