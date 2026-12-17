'''版本测试范围、排除项、需求覆盖率、Agent 与分析报告联动测试。'''

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from stsd.access import (
    AddProjectVersion,
    CreateProject,
    Document,
    ExclusionItem,
    GetProjectVersion,
    InvalidArgument,
    ScopeItem,
    UpdateProjectVersionScope,
    VersionScope,
    build_access_app,
)
from stsd.access.adapters import orm as access_orm
from stsd.agent import tools
from stsd.agent.context import ContextAssembler
from stsd.agent.deps import AgentDeps, AgentSettings
from stsd.agent.state import ContextReference
from stsd.agent.tools import ToolContext
from stsd.api import create_app
from stsd.bootstrap import bootstrap
from stsd.config import get_engine, get_session_factory
from stsd.integration.agent import (
    AccessProjectContextReader,
    LibraryAgentReader,
    LibraryWriterAdapter,
    ResultsAgentRunReader,
    TaskWriterAdapter,
)
from stsd.integration.version_coverage import AnalysisVersionScopeReader
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import PytestImplementation, package_from_files
from stsd.task.analysis import (
    ConfirmAnalysis,
    CreateAnalysis,
    EvidenceRef,
    GenerateRunReport,
    ResultSnapshot,
    build_analysis_app,
)
from stsd.task.analysis.adapters import orm as analysis_orm
from tests.auth_helpers import register_and_login

ACTOR = 'actor-1'


def _multi_env_config() -> dict:
    return {
        'default_env_id': 'baseline',
        'environments': [
            {
                'id': 'baseline',
                'name': '正确基线',
                'target_version': 'baseline-v1.0',
                'base_url': 'http://example.test',
                'variables': {},
                'hooks': {},
                'allow_trial': True,
            }
        ],
    }


def _impl_payload() -> dict:
    main_file = 'tests/test_scope.py'
    files = {
        main_file: 'def test_ok():\n    assert True\n',
    }
    impl = PytestImplementation(
        source=package_from_files(files),
        python_version=f'{sys.version_info.major}.{sys.version_info.minor}',
        main_file=main_file,
        inputs=('base_url',),
    )
    return {'implementation': impl.to_dict(), 'files': files}


class VersionScopeDomainAndMigrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        access_orm.start_mappers()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / 'access_scope.db'
        self.engine = get_engine(f'sqlite:///{self.db_path}')

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def test_version_scope_validation_and_dedup(self) -> None:
        with self.assertRaises(InvalidArgument):
            ScopeItem(kind='requirement', ref='   ')
        with self.assertRaises(InvalidArgument):
            ExclusionItem(target='')

        scope = VersionScope(
            summary='  覆盖核心订单主链路  ',
            in_scope=(
                ScopeItem(kind='requirement', ref='REQ-01', title='下单'),
                ScopeItem(kind='requirement', ref='req-01', title='重复'),
                ScopeItem(kind='endpoint', ref='POST /orders', note='必测'),
            ),
            exclusions=(
                ExclusionItem(target='REQ-99', reason='下个迭代交付'),
                ExclusionItem(target='req-99', reason='重复排除'),
            ),
        )
        self.assertEqual(scope.summary, '覆盖核心订单主链路')
        self.assertEqual(len(scope.in_scope), 2)
        self.assertEqual(scope.in_scope[0].ref, 'REQ-01')
        self.assertEqual(len(scope.exclusions), 1)
        self.assertEqual(scope.exclusions[0].reason, '下个迭代交付')

    def test_create_update_and_legacy_schema_upgrade(self) -> None:
        # 模拟旧库：project_versions 表无 scope 列
        conn = sqlite3.connect(self.db_path)
        conn.executescript(
            '''
            CREATE TABLE users (
                user_id VARCHAR PRIMARY KEY,
                name VARCHAR NOT NULL,
                email VARCHAR,
                password_hash VARCHAR NOT NULL,
                created_by VARCHAR NOT NULL,
                created_at DATETIME NOT NULL
            );
            CREATE TABLE projects (
                project_id VARCHAR PRIMARY KEY,
                name VARCHAR NOT NULL,
                web_config TEXT NOT NULL,
                created_by VARCHAR NOT NULL,
                created_at DATETIME NOT NULL
            );
            CREATE TABLE project_members (
                project_id VARCHAR NOT NULL,
                user_id VARCHAR NOT NULL,
                added_by VARCHAR NOT NULL,
                added_at DATETIME NOT NULL,
                PRIMARY KEY (project_id, user_id)
            );
            CREATE TABLE project_versions (
                project_id VARCHAR NOT NULL,
                proj_ver VARCHAR NOT NULL,
                docs TEXT NOT NULL,
                created_by VARCHAR NOT NULL,
                created_at DATETIME NOT NULL,
                PRIMARY KEY (project_id, proj_ver)
            );
            INSERT INTO projects VALUES (
                'proj-legacy', 'Legacy', '{"default_env_id":"d","environments":[]}',
                'actor-1', '2026-12-01T00:00:00'
            );
            INSERT INTO project_versions VALUES (
                'proj-legacy', 'v0.9', '[{"doc_id":"d1","name":"需求","kind":"requirements","text":"旧需求"}]',
                'actor-1', '2026-12-01T00:00:00'
            );
            '''
        )
        conn.commit()
        conn.close()

        access_orm.upgrade_schema(self.engine)
        access_orm.upgrade_schema(self.engine)  # 幂等

        access = build_access_app(get_session_factory(self.engine))
        legacy_ver = access.get_project_version(
            GetProjectVersion(project_id='proj-legacy', proj_ver='v0.9')
        )
        self.assertEqual(legacy_ver.scope.summary, '')
        self.assertEqual(legacy_ver.scope.in_scope, ())
        self.assertEqual(legacy_ver.scope.exclusions, ())

        # 补录旧版本范围，并测试带 scope 新建版本
        updated = access.update_project_version_scope(
            UpdateProjectVersionScope(
                actor_id=ACTOR,
                project_id='proj-legacy',
                proj_ver='v0.9',
                scope=VersionScope(
                    summary='补录范围',
                    in_scope=(ScopeItem(kind='requirement', ref='REQ-01'),),
                    exclusions=(ExclusionItem(target='REQ-02', reason='暂缓'),),
                ),
            )
        )
        self.assertEqual(updated.scope.summary, '补录范围')
        self.assertEqual(updated.scope.in_scope[0].ref, 'REQ-01')
        self.assertEqual(updated.scope.exclusions[0].target, 'REQ-02')

        proj = access.create_project(
            CreateProject(
                actor_id=ACTOR,
                project_name='NewProj',
                web_config=_multi_env_config(),
            )
        )
        created = access.add_project_version(
            AddProjectVersion(
                actor_id=ACTOR,
                project_id=proj.project_id,
                proj_ver='v1.0',
                docs=[Document('requirements', '需求文档')],
                scope=VersionScope(summary='首轮基线'),
            )
        )
        self.assertEqual(created.scope.summary, '首轮基线')


class VersionScopeHttpAndCoverageTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                'STSD_WORK_ROOT': str(base / 'exec'),
                'STSD_RUNTIME': 'local',
            },
        )
        self._env.start()
        self.engine = get_engine(f'sqlite:///{base / "api.db"}')
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / 'files'),
            start_worker=False,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers, _ = register_and_login(self.client)

        project = self.client.post(
            '/api/projects',
            headers=self.headers,
            json={'name': 'Demo', 'web_config': _multi_env_config()},
        ).json()
        self.project_id = project['project_id']

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    def test_scope_routes_and_coverage_calculation(self) -> None:
        # 1. 创建版本时带 scope
        resp = self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'docs': [{'kind': 'requirements', 'text': 'REQ-01, REQ-02'}],
                'scope': {
                    'summary': '验证用户与订单',
                    'in_scope': [
                        {'kind': 'requirement', 'ref': 'REQ-01', 'title': '登录'},
                        {'kind': 'requirement', 'ref': 'REQ-02', 'title': '下单'},
                        {'kind': 'endpoint', 'ref': 'POST /orders', 'title': '创建订单'},
                    ],
                    'exclusions': [
                        {'target': 'REQ-03', 'reason': '第三方支付沙箱未就绪'},
                    ],
                },
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        self.assertEqual(data['scope']['summary'], '验证用户与订单')
        self.assertEqual(len(data['scope']['in_scope']), 3)
        self.assertEqual(len(data['scope']['exclusions']), 1)

        # 2. 创建目录与两个测试点：tp1(REQ-01) 冻结，tp2(REQ-02) 保持草稿
        section = self.client.post(
            f'/api/projects/{self.project_id}/library/sections',
            headers=self.headers,
            json={'name': '核心', 'parent_id': None},
        ).json()
        tp1 = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': section['node_id'],
                'name': '登录成功',
                'proj_ver': 'v1.0',
                'requirements': [{'req_id': 'req-01', 'title': '登录'}],
            },
        ).json()
        tp2 = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': section['node_id'],
                'name': '下单草稿',
                'proj_ver': 'v1.0',
                'requirements': [{'req_id': 'REQ-02', 'title': '下单'}],
            },
        ).json()
        self.assertIsNotNone(tp2['node_id'])

        # 未冻结前覆盖率应为 0 / 2
        cov0 = self.client.get(
            f'/api/projects/{self.project_id}/versions/v1.0/coverage',
            headers=self.headers,
        ).json()
        self.assertEqual(cov0['covered_count'], 0)
        self.assertEqual(cov0['total_count'], 2)
        self.assertEqual(cov0['coverage_rate'], 0.0)
        self.assertEqual(cov0['uncovered_req_ids'], ['REQ-01', 'REQ-02'])
        self.assertEqual(cov0['frozen_testpoint_count'], 0)
        self.assertEqual(cov0['exclusion_count'], 1)

        # 冻结 tp1 后，仅 tp1 计入覆盖（1 / 2 = 0.5）
        self.client.put(
            f'/api/library/testpoints/{tp1["node_id"]}/revisions/1/implementation',
            headers=self.headers,
            json=_impl_payload(),
        )
        self.client.post(
            f'/api/library/testpoints/{tp1["node_id"]}/revisions/1/freeze',
            headers=self.headers,
        )
        cov1 = self.client.get(
            f'/api/projects/{self.project_id}/versions/v1.0/coverage',
            headers=self.headers,
        ).json()
        self.assertEqual(cov1['covered_count'], 1)
        self.assertEqual(cov1['total_count'], 2)
        self.assertEqual(cov1['coverage_rate'], 0.5)
        self.assertEqual(cov1['uncovered_req_ids'], ['REQ-02'])
        self.assertEqual(cov1['frozen_testpoint_count'], 1)
        self.assertTrue(cov1['items'][0]['covered'])
        self.assertEqual(
            cov1['items'][0]['frozen_cases'][0]['testpoint_id'], tp1['node_id']
        )

        # 3. PUT 更新范围，清空需求条目后 total_count=0 且 coverage_rate=None
        put_resp = self.client.put(
            f'/api/projects/{self.project_id}/versions/v1.0/scope',
            headers=self.headers,
            json={
                'summary': '仅接口冒烟',
                'in_scope': [{'kind': 'endpoint', 'ref': 'GET /health'}],
                'exclusions': [],
            },
        )
        self.assertEqual(put_resp.status_code, 200, put_resp.text)
        cov2 = self.client.get(
            f'/api/projects/{self.project_id}/versions/v1.0/coverage',
            headers=self.headers,
        ).json()
        self.assertEqual(cov2['total_count'], 0)
        self.assertIsNone(cov2['coverage_rate'])
        self.assertEqual(cov2['exclusion_count'], 0)


class AgentAndAnalysisScopeIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        access_orm.start_mappers()
        analysis_orm.start_mappers()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.engine = get_engine(f'sqlite:///{base / "integration.db"}')
        self.sf = get_session_factory(self.engine)
        self.ctx = bootstrap(
            session_factory=self.sf,
            file_store=LocalFileStore(base / 'files'),
        )
        project = self.ctx.access.create_project(
            CreateProject(
                actor_id=ACTOR,
                project_name='IntegrationProj',
                web_config=_multi_env_config(),
            )
        )
        self.project_id = project.project_id
        self.ctx.access.add_project_version(
            AddProjectVersion(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1.0',
                docs=[Document('requirements', '# 需求\nREQ-01 支持下单')],
                scope=VersionScope(
                    summary='首轮核心范围',
                    in_scope=(
                        ScopeItem(kind='requirement', ref='REQ-01', title='下单'),
                    ),
                    exclusions=(
                        ExclusionItem(target='REQ-09', reason='环境不支持'),
                    ),
                ),
            )
        )

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def test_agent_tool_and_context_include_version_scope(self) -> None:
        deps = AgentDeps(
            projects=AccessProjectContextReader(self.ctx.access),
            library=LibraryAgentReader(self.ctx.library),
            runs=ResultsAgentRunReader(
                self.ctx.task.results, self.ctx.task.planning.get_task_detail
            ),
            writer=LibraryWriterAdapter(self.ctx.library),
            tasks=TaskWriterAdapter(self.ctx.task.planning),
            llm=None,  # type: ignore[arg-type]
            settings=AgentSettings(),
        )
        tool = tools.find_tool('get_version_scope')
        self.assertIsNotNone(tool)
        tool_ctx = ToolContext(
            actor_id=ACTOR,
            project_id=self.project_id,
            projects=deps.projects,
            library=deps.library,
            runs=deps.runs,
            writer=deps.writer,
            tasks=deps.tasks,
            settings=deps.settings,
        )
        result = tool.execute(tool_ctx, {'proj_ver': 'v1.0'})
        self.assertEqual(result['summary'], '首轮核心范围')
        self.assertEqual(result['in_scope'][0]['ref'], 'REQ-01')
        self.assertEqual(result['exclusions'][0]['target'], 'REQ-09')

        prepared = ContextAssembler(deps).assemble(
            self.project_id,
            (ContextReference(kind='project_version', target_id='v1.0'),),
        )
        self.assertIn('### 本轮测试范围与排除项', prepared.hydrated)
        self.assertIn('首轮核心范围', prepared.hydrated)
        self.assertIn('REQ-09：环境不支持', prepared.hydrated)

    def test_analysis_run_report_appends_scope_and_coverage_appendix(
        self,
    ) -> None:
        snap = ResultSnapshot(
            run_id='run-scope-1',
            task_id='task-1',
            task_name='基线回归',
            project_version='v1.0',
            target_base_url='http://example.test',
            testpoint_id='tp-1',
            revision_ver=1,
            testpoint_name='下单接口',
            status='failed',
            duration_ms=12.0,
            received_at='2026-12-17T06:00:00Z',
            env_name='正确基线',
            target_version='baseline-v1.0',
        )

        class FakeEvidence:
            def get_result(self, project_id, run_id, testpoint_id, revision_ver):
                return snap

            def get_results(self, project_id, run_id):
                return (snap,)

            def get_traces(self, project_id, run_id, testpoint_id, revision_ver):
                return ()

        class FakeRunAssistant:
            def __init__(self) -> None:
                self.last_request = None

            def generate(self, request):
                self.last_request = request
                return '# 运行分析报告\n\n正文内容。'

        assistant = FakeRunAssistant()
        analysis = build_analysis_app(
            self.sf,
            FakeEvidence(),
            run_assistant=assistant,
            version_scopes=AnalysisVersionScopeReader(
                self.ctx.access, self.ctx.library
            ),
        )
        created = analysis.create_analysis(
            CreateAnalysis(
                project_id=self.project_id,
                actor_id=ACTOR,
                run_id='run-scope-1',
                testpoint_id='tp-1',
                revision_ver=1,
                category='product_defect',
                basis='状态码不符合预期',
                evidence=(EvidenceRef.from_values('output', excerpt='500'),),
                expected='200',
                actual='500',
                repro_steps='POST /orders',
                environment='baseline-v1.0',
            )
        )
        analysis.confirm_analysis(
            ConfirmAnalysis(
                project_id=self.project_id,
                actor_id=ACTOR,
                analysis_id=created.analysis_id,
            )
        )
        report = analysis.generate_run_report(
            GenerateRunReport(
                project_id=self.project_id,
                actor_id=ACTOR,
                run_id='run-scope-1',
            )
        )
        self.assertIsNotNone(assistant.last_request)
        self.assertEqual(assistant.last_request.target_version, 'baseline-v1.0')
        self.assertIsNotNone(assistant.last_request.version_scope)
        self.assertEqual(
            assistant.last_request.version_scope.total_requirements, 1
        )
        self.assertEqual(assistant.last_request.version_scope.covered_count, 0)
        self.assertIn(
            '## 附：本轮范围、排除项与需求覆盖统计（确定性统计）',
            report.content,
        )
        self.assertIn('0 / 1（0.0%）', report.content)
        self.assertIn('`REQ-09`：环境不支持', report.content)


if __name__ == '__main__':
    unittest.main()
