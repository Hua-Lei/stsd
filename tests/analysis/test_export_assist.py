"""模型辅助与 Markdown 导出测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from stsd.agent.ports import LLMCompleted, LLMRequest
from stsd.api import create_app
from stsd.config import get_engine, get_session_factory
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.execution import CheckResult, HttpTrace, RevisionResult
from stsd.task.analysis import (
    AnalysisSuggestion,
    AssistAnalysis,
    ConfirmAnalysis,
    CreateAnalysis,
    EvidenceRef,
    ExportAnalysis,
    ResultSnapshot,
    build_analysis_app,
)
from stsd.task.analysis.adapters import orm as analysis_orm
from stsd.task.analysis.adapters.files import LocalAnalysisExporter
from tests.auth_helpers import register_and_login
from stsd.task.results import RecordTaskResults


class FakeEvidence:
    def __init__(self, snapshots: tuple[ResultSnapshot, ...]) -> None:
        self.snapshots = snapshots

    def get_result(self, project_id, run_id, testpoint_id, revision_ver):
        for item in self.get_results(project_id, run_id) or ():
            if (
                item.testpoint_id == testpoint_id
                and item.revision_ver == revision_ver
            ):
                return item
        return None

    def get_results(self, project_id, run_id):
        items = tuple(
            item for item in self.snapshots if item.run_id == run_id
        )
        return items or None

    def get_traces(self, project_id, run_id, testpoint_id, revision_ver):
        return ()


class FakeProjectNames:
    def get_name(self, project_id: str) -> str | None:
        return 'Demo'


class FakeAssistant:
    def suggest(self, request):
        return AnalysisSuggestion(
            category='environment_issue',
            basis='连接被拒绝',
            model_analysis='目标服务没有启动',
            environment='http://example.test',
        )


FAILED = ResultSnapshot(
    run_id='run-1',
    task_id='task-1',
    task_name='登录回归',
    project_version='v1.0',
    target_base_url='http://example.test',
    testpoint_id='tp-1',
    revision_ver=1,
    testpoint_name='登录成功',
    status='failed',
    output='ConnectionError: refused',
    checks=(
        CheckResult(
            name='test_login',
            status='failed',
            duration_ms=12.0,
            message='AssertionError: 500',
        ),
    ),
    duration_ms=25.0,
    received_at='2026-12-14T06:00:00.000Z',
)


class ExportServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "export.db"}'
        )
        analysis_orm.start_mappers()
        analysis_orm.metadata.create_all(self.engine)
        self.sf = get_session_factory(self.engine)
        self.exports = Path(self._tmp.name) / 'exports'
        self.app = build_analysis_app(
            self.sf,
            FakeEvidence((FAILED,)),
            FakeAssistant(),
            exporter=LocalAnalysisExporter(self.exports),
            project_names=FakeProjectNames(),
        )

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def create(self, **overrides):
        values = {
            'project_id': 'project-1',
            'actor_id': 'user-1',
            'run_id': 'run-1',
            'testpoint_id': 'tp-1',
            'revision_ver': 1,
            'category': 'environment_issue',
            'basis': '目标服务拒绝连接',
            'environment': 'http://example.test',
            'evidence': (
                EvidenceRef.from_values(
                    'check', check_name='test_login', note='断言失败'
                ),
                EvidenceRef.from_values(
                    'output', excerpt='ConnectionError: refused'
                ),
            ),
        }
        values.update(overrides)
        return self.app.create_analysis(CreateAnalysis(**values))

    def test_confirm_auto_exports_markdown(self) -> None:
        view = self.create()
        confirmed = self.app.confirm_analysis(
            ConfirmAnalysis(
                project_id='project-1',
                actor_id='user-2',
                analysis_id=view.analysis_id,
            )
        )
        self.assertEqual(confirmed.status, 'confirmed')
        self.assertIsNotNone(confirmed.export)
        assert confirmed.export is not None
        path = Path(confirmed.export.file_path)
        self.assertTrue(path.exists())
        content = path.read_text(encoding='utf-8')
        self.assertIn('# 失败研判：登录成功', content)
        self.assertIn('document: "failure-triage"', content)
        self.assertIn('## 执行证据', content)
        self.assertIn('#### `test_login` · failed', content)
        self.assertIn('AssertionError: 500', content)
        self.assertNotIn('## 缺陷报告', content)
        self.assertIn('导出方式：自动（确认时）', content)
        self.assertIn('Demo', content)
        self.assertEqual(path.parent, self.exports / 'triage' / 'project-1')

    def test_product_defect_report_export(self) -> None:
        view = self.create(
            category='product_defect',
            basis='接口返回 500',
            expected='返回 200',
            actual='返回 500',
            repro_steps='1. 调用 /login',
            environment='http://example.test',
            evidence=(
                EvidenceRef.from_values(
                    'output', excerpt='AssertionError: 500'
                ),
            ),
        )
        confirmed = self.app.confirm_analysis(
            ConfirmAnalysis(
                project_id='project-1',
                actor_id='user-1',
                analysis_id=view.analysis_id,
            )
        )
        assert confirmed.export is not None
        content = confirmed.export.content
        self.assertIn('## 缺陷报告', content)
        self.assertIn('### 预期结果', content)
        self.assertIn('返回 200', content)
        self.assertIn('### 重现步骤', content)
        self.assertIn('1. 调用 /login', content)
        self.assertIn('导出方式：自动（确认时）', content)

    def test_manual_export_marks_mode(self) -> None:
        view = self.create()
        exported = self.app.export_analysis(
            ExportAnalysis(
                project_id='project-1',
                actor_id='user-1',
                analysis_id=view.analysis_id,
            )
        )
        self.assertIn('导出方式：手动导出', exported.content)
        self.assertTrue(Path(exported.file_path).exists())

    def test_assist_uses_snapshot_evidence(self) -> None:
        view = self.app.assist_analysis(
            AssistAnalysis(
                project_id='project-1',
                actor_id='user-1',
                run_id='run-1',
                testpoint_id='tp-1',
                revision_ver=1,
            )
        )
        self.assertEqual(view.category, 'environment_issue')
        self.assertEqual(view.model_analysis, '目标服务没有启动')


class FakeLLM:
    def __init__(self, text: str) -> None:
        self.text = text
        self.requests: list[LLMRequest] = []

    def stream(self, request: LLMRequest):
        self.requests.append(request)
        yield LLMCompleted(text=self.text)


class ExportApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                'STSD_WORK_ROOT': str(base / 'exec'),
                'STSD_RUNTIME': 'local',
                'STSD_EXPORT_ROOT': str(base / 'exports'),
            },
        )
        self._env.start()
        self.engine = get_engine(f'sqlite:///{base / "export-api.db"}')
        self.llm = FakeLLM(
            json.dumps(
                {
                    'category': 'environment_issue',
                    'basis': '目标服务拒绝连接',
                    'model_analysis': '端口没有监听',
                }
            )
        )
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / 'files'),
            llm=self.llm,
            start_worker=False,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers, self.user = register_and_login(
            self.client, 'Alice', 'alice@example.com'
        )
        self.client.headers.update(self.headers)
        project = self.client.post(
            '/api/projects',
            headers=self.headers,
            json={
                'name': 'Demo',
                'web_config': {
                    'default_env_id': 'default',
                    'environments': [
                        {
                            'id': 'default',
                            'name': '默认环境',
                            'base_url': 'http://example.test',
                        }
                    ],
                },
            },
        ).json()
        self.project_id = project['project_id']
        self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'docs': [{'kind': 'requirements', 'text': '需求'}],
            },
        )
        task = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers,
            json={'project_version': 'v1.0', 'title': '回归'},
        ).json()
        self.app.state.context.task.results.record_task_results(
            RecordTaskResults(
                task_id=task['task_id'],
                run_id='run-1',
                task_name='回归',
                project_version='v1.0',
                target_base_url='http://example.test',
                results=(
                    RevisionResult(
                        testpoint_id='tp-1',
                        revision_ver=1,
                        status='failed',
                        output='ConnectionError: refused',
                        checks=(
                            CheckResult(
                                name='test_login', status='failed'
                            ),
                        ),
                        http_traces=(
                            HttpTrace(
                                check_name='test_login',
                                method='POST',
                                url='http://example.test/login',
                                request_headers={},
                                request_body='{"user":"a"}',
                                status_code=500,
                                response_headers={},
                                response_body='{"error":"boom"}',
                                duration_ms=8.0,
                            ),
                        ),
                    ),
                    RevisionResult(
                        testpoint_id='tp-2',
                        revision_ver=1,
                        status='passed',
                        output='ok',
                    ),
                ),
            )
        )

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    def test_assist_then_confirm_and_export(self) -> None:
        assist = self.client.post(
            f'/api/projects/{self.project_id}/analyses/assist',
            headers=self.headers,
            json={
                'run_id': 'run-1',
                'testpoint_id': 'tp-1',
                'revision_ver': 1,
            },
        )
        self.assertEqual(assist.status_code, 200)
        self.assertEqual(assist.json()['category'], 'environment_issue')

        created = self.client.post(
            f'/api/projects/{self.project_id}/analyses',
            headers=self.headers,
            json={
                'run_id': 'run-1',
                'testpoint_id': 'tp-1',
                'revision_ver': 1,
                'category': 'environment_issue',
                'basis': '目标服务拒绝连接',
                'suggested_category': 'environment_issue',
                'model_analysis': '端口没有监听',
                'environment': 'http://example.test',
                'evidence': [
                    {'kind': 'check', 'check_name': 'test_login'},
                    {'kind': 'http_trace', 'trace_index': 0},
                ],
            },
        )
        self.assertEqual(created.status_code, 201)
        analysis_id = created.json()['analysis_id']

        confirmed = self.client.post(
            f'/api/projects/{self.project_id}/analyses/{analysis_id}/confirm',
            headers=self.headers,
        )
        self.assertEqual(confirmed.status_code, 200)
        body = confirmed.json()
        self.assertIsNone(body['export_error'])
        exported = body['export']
        self.assertIsNotNone(exported)
        path = Path(exported['file_path'])
        self.assertTrue(path.exists())
        content = path.read_text(encoding='utf-8')
        self.assertIn('#### 1. POST http://example.test/login · 500', content)
        self.assertIn('{"error":"boom"}', content)
        self.assertIn('端口没有监听', content)

        manual = self.client.post(
            f'/api/projects/{self.project_id}/analyses/{analysis_id}/export',
            headers=self.headers,
        )
        self.assertEqual(manual.status_code, 200)
        self.assertEqual(manual.json()['file_name'], exported['file_name'])
        self.assertIn('导出方式：手动导出', manual.json()['content'])
