'''需求覆盖、范围更新与版本差异影响分析 Agent 工具测试。'''

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import text

from stsd.access import (
    AddProjectVersion,
    CreateProject,
    CreateUser,
    Document,
    ExclusionItem,
    GetProjectVersion,
    ScopeItem,
    UserInfo,
    VersionScope,
)
from stsd.agent import (
    GetSession,
    OperationDecision,
    ResolveOperations,
    StartSession,
    store as agent_store,
    tools,
)
from stsd.bootstrap import bootstrap
from stsd.config import get_engine, get_session_factory
from stsd.library import (
    AddTestPoint,
    AuditAndFreeze,
    CreateSection,
    RequirementRef,
    SetImplementation,
    TestCaseSpec,
)
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import PytestImplementation, package_from_files

from tests.test_agent_service import ScriptedLLM, tool_call, tool_script

OPENAPI_V1 = json.dumps(
    {
        'openapi': '3.0.3',
        'info': {'title': 'Orders API', 'version': '1.0'},
        'paths': {
            '/orders': {
                'get': {
                    'summary': 'List orders',
                    'parameters': [
                        {'name': 'status', 'in': 'query', 'schema': {'type': 'string'}}
                    ],
                    'responses': {'200': {'description': 'ok'}},
                },
                'post': {
                    'summary': 'Create order',
                    'requestBody': {
                        'content': {
                            'application/json': {
                                'schema': {'type': 'object', 'properties': {'sku': {'type': 'string'}}}
                            }
                        }
                    },
                    'responses': {'201': {'description': 'created'}},
                },
            },
            '/legacy': {
                'delete': {
                    'summary': 'Legacy endpoint',
                    'responses': {'204': {'description': 'deleted'}},
                }
            },
        },
    }
)

OPENAPI_V2 = json.dumps(
    {
        'openapi': '3.0.3',
        'info': {'title': 'Orders API', 'version': '2.0'},
        'paths': {
            '/orders': {
                'get': {
                    'summary': 'List orders v2',
                    'parameters': [
                        {'name': 'status', 'in': 'query', 'schema': {'type': 'string'}},
                        {'name': 'page', 'in': 'query', 'schema': {'type': 'integer'}},
                    ],
                    'responses': {'200': {'description': 'ok'}, '400': {'description': 'bad'}},
                },
                'post': {
                    'summary': 'Create order',
                    'requestBody': {
                        'content': {
                            'application/json': {
                                'schema': {'type': 'object', 'properties': {'sku': {'type': 'string'}}}
                            }
                        }
                    },
                    'responses': {'201': {'description': 'created'}},
                },
            },
            '/refunds': {
                'post': {
                    'summary': 'Create refund',
                    'responses': {'201': {'description': 'created'}},
                }
            },
        },
    }
)


class CoverageAndDiffToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.engine = get_engine(f'sqlite:///{Path(self._tmp.name) / "app.db"}')
        self.session_factory = get_session_factory(self.engine)
        self.llm = ScriptedLLM()
        self.ctx = bootstrap(
            self.session_factory,
            file_store=LocalFileStore(Path(self._tmp.name) / 'files'),
            work_root=Path(self._tmp.name) / 'work',
            llm=self.llm,
        )
        user = self.ctx.access.create_user(
            CreateUser(
                actor_id='system',
                user_info=UserInfo(
                    name='Tester', email='t@example.com', password='secret'
                ),
            )
        )
        self.actor_id = user.user_id
        project = self.ctx.access.create_project(
            CreateProject(
                actor_id=self.actor_id,
                project_name='Demo Project',
                web_config={'default_env_id': '', 'environments': []},
            )
        )
        self.project_id = project.project_id

        self.ctx.access.add_project_version(
            AddProjectVersion(
                actor_id=self.actor_id,
                project_id=self.project_id,
                proj_ver='v1.0',
                docs=[
                    Document(kind='requirements', name='需求文档', text='REQ-01 创建订单\nREQ-02 旧版清理\n'),
                    Document(kind='openapi', name='Orders API', text=OPENAPI_V1),
                ],
                scope=VersionScope(
                    summary='v1 范围',
                    in_scope=(
                        ScopeItem(kind='requirement', ref='REQ-01', title='创建订单'),
                        ScopeItem(kind='requirement', ref='REQ-02', title='旧版清理'),
                        ScopeItem(kind='endpoint', ref='GET /orders', title='订单列表'),
                    ),
                    exclusions=(),
                ),
            )
        )
        self.ctx.access.add_project_version(
            AddProjectVersion(
                actor_id=self.actor_id,
                project_id=self.project_id,
                proj_ver='v2.0',
                docs=[
                    Document(kind='requirements', name='需求文档', text='REQ-01 创建订单（增强）\nREQ-03 退款申请\n'),
                    Document(kind='openapi', name='Orders API', text=OPENAPI_V2),
                ],
                scope=VersionScope(
                    summary='v2 范围',
                    in_scope=(
                        ScopeItem(kind='requirement', ref='REQ-01', title='创建订单（增强）'),
                        ScopeItem(kind='requirement', ref='REQ-03', title='退款申请'),
                        ScopeItem(kind='endpoint', ref='GET /orders', title='订单列表'),
                        ScopeItem(kind='endpoint', ref='POST /refunds', title='创建退款'),
                    ),
                    exclusions=(ExclusionItem(target='DELETE /legacy', reason='已下线'),),
                ),
            )
        )

        section = self.ctx.library.create_section(
            CreateSection(
                actor_id=self.actor_id,
                project_id=self.project_id,
                parent_id=None,
                name='订单模块',
            )
        )
        # TP1: frozen, REQ-01 + POST /orders (unaffected by endpoint, but REQ-01 title modified)
        tp1 = self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor_id,
                project_id=self.project_id,
                section_id=section.node_id,
                proj_ver='v1.0',
                name='创建订单成功',
                requirements=[RequirementRef(req_id='REQ-01', title='创建订单')],
                spec=TestCaseSpec(endpoint='POST /orders'),
            )
        )
        impl_files = {'tests/test_order.py': 'def test_ok():\n    assert True\n'}
        impl = PytestImplementation(
            source=package_from_files(impl_files),
            python_version=f'{sys.version_info.major}.{sys.version_info.minor}',
            main_file='tests/test_order.py',
            inputs=('base_url',),
        )
        self.ctx.library.set_implementation(
            SetImplementation(
                actor_id=self.actor_id,
                testpoint_id=tp1.node_id,
                revision_ver=1,
                implementation=impl,
                files=impl_files,
            )
        )
        self.ctx.library.audit_and_freeze(
            AuditAndFreeze(
                actor_id=self.actor_id,
                testpoint_id=tp1.node_id,
                revision_ver=1,
            )
        )
        # TP2: draft, GET /orders (changed in v2)
        self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor_id,
                project_id=self.project_id,
                section_id=section.node_id,
                proj_ver='v1.0',
                name='查询订单列表',
                requirements=[],
                spec=TestCaseSpec(endpoint='GET /orders'),
            )
        )
        # TP3: draft, REQ-02 + DELETE /legacy (removed & excluded in v2)
        self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor_id,
                project_id=self.project_id,
                section_id=section.node_id,
                proj_ver='v1.0',
                name='旧版接口删除',
                requirements=[RequirementRef(req_id='REQ-02', title='旧版清理')],
                spec=TestCaseSpec(endpoint='DELETE /legacy'),
            )
        )
        # TP4: draft, unmapped
        self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor_id,
                project_id=self.project_id,
                section_id=section.node_id,
                proj_ver='v1.0',
                name='无关健康检查',
                requirements=[],
                spec=TestCaseSpec(endpoint='GET /health'),
            )
        )

    def tearDown(self) -> None:
        self.ctx.shutdown()
        self.engine.dispose()
        self._tmp.cleanup()

    def _run_tool(self, name: str, arguments: dict) -> dict:
        self.llm.add(tool_script(tool_call('call_1', name, json.dumps(arguments))))
        turn = self.ctx.agent.start_session_stream(
            StartSession(
                actor_id=self.actor_id,
                project_id=self.project_id,
                prompt=f'run {name}',
                references=(),
            )
        )
        list(turn.events)
        session = self.ctx.agent.get_session(
            GetSession(actor_id=self.actor_id, session_id=turn.session_id)
        )
        for msg in session.messages:
            if msg.role == 'tool':
                return json.loads(msg.content)
        raise AssertionError(f'no tool message returned for {name}')

    def test_get_version_coverage_reports_frozen_draft_and_unmapped(self) -> None:
        result = self._run_tool('get_version_coverage', {'proj_ver': 'v1.0'})
        self.assertEqual(result['covered_count'], 1)
        self.assertEqual(result['total_count'], 2)
        self.assertEqual(result['coverage_rate'], 0.5)
        self.assertEqual(result['uncovered_req_ids'], ['REQ-02'])
        self.assertEqual(result['draft_only_req_ids'], ['REQ-02'])
        self.assertEqual(result['frozen_testpoint_count'], 1)
        self.assertEqual(result['total_testpoint_count'], 4)
        self.assertEqual(result['unmapped_testpoint_count'], 1)
        self.assertEqual(result['unmapped_testpoints'][0]['name'], '无关健康检查')

    def test_diff_project_versions_analyzes_openapi_docs_scope_and_impact(
        self,
    ) -> None:
        result = self._run_tool(
            'diff_project_versions',
            {'base_ver': 'v1.0', 'target_ver': 'v2.0'},
        )
        self.assertEqual(result['summary']['added_endpoints'], 1)
        self.assertEqual(result['summary']['removed_endpoints'], 1)
        self.assertEqual(result['summary']['changed_endpoints'], 1)
        self.assertEqual(result['summary']['modified_docs'], 1)

        changed_ep = result['openapi_diff']['changed'][0]
        self.assertEqual(changed_ep['method'], 'GET')
        self.assertEqual(changed_ep['path'], '/orders')
        self.assertIn('parameters', changed_ep['changed_aspects'])
        self.assertIn('responses', changed_ep['changed_aspects'])

        doc_mod = result['document_diff']['modified'][0]
        self.assertIn('+REQ-03 退款申请', doc_mod['diff_excerpt'])

        impact = result['impact']
        revise_names = {item['name'] for item in impact['to_revise']}
        deprecate_names = {item['name'] for item in impact['to_deprecate_or_review']}
        self.assertEqual(revise_names, {'创建订单成功', '查询订单列表'})
        self.assertEqual(deprecate_names, {'旧版接口删除'})
        self.assertEqual(impact['unaffected_count'], 1)
        uncovered_refs = {
            (item['kind'], item['ref']) for item in impact['uncovered_new_items']
        }
        self.assertIn(('requirement', 'REQ-03'), uncovered_refs)
        self.assertIn(('endpoint', 'POST /refunds'), uncovered_refs)

    def test_update_version_scope_is_approval_gated_and_persists(self) -> None:
        spec = tools.find_tool('update_version_scope')
        self.assertIsNotNone(spec)
        assert spec is not None
        self.assertTrue(spec.requires_approval)

        args = {
            'proj_ver': 'v2.0',
            'summary': '更新后的 v2 范围',
            'in_scope': [
                {'kind': 'requirement', 'ref': 'REQ-03', 'title': '退款申请'},
                {'kind': 'requirement', 'ref': 'req-03', 'title': '重复去重'},
            ],
            'exclusions': [{'target': 'DELETE /legacy', 'reason': '已下线'}],
        }
        self.llm.add(
            tool_script(tool_call('call_scope', 'update_version_scope', json.dumps(args)))
        )
        turn = self.ctx.agent.start_session_stream(
            StartSession(
                actor_id=self.actor_id,
                project_id=self.project_id,
                prompt='更新版本范围',
                references=(),
            )
        )
        list(turn.events)
        session = self.ctx.agent.get_session(
            GetSession(actor_id=self.actor_id, session_id=turn.session_id)
        )
        self.assertEqual(session.status, 'awaiting_op')
        op = session.operations[0]
        self.assertEqual(op.kind, 'update_version_scope')
        self.assertEqual(len(op.payload['in_scope']), 1)

        self.llm.add({'text': '已更新版本范围', 'tool_calls': []})
        resolved = self.ctx.agent.resolve_operations(
            ResolveOperations(
                actor_id=self.actor_id,
                session_id=turn.session_id,
                decisions=[OperationDecision(op.operation_id, 'approve')],
            )
        )
        self.assertEqual(resolved.operations[0].status, 'approved')
        version = self.ctx.access.get_project_version(
            GetProjectVersion(project_id=self.project_id, proj_ver='v2.0')
        )
        self.assertEqual(version.scope.summary, '更新后的 v2 范围')
        self.assertEqual([i.ref for i in version.scope.in_scope], ['REQ-03'])

    def test_upgrade_operation_kinds_supports_update_version_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = get_engine(f'sqlite:///{Path(tmp) / "legacy.db"}')
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "CREATE TABLE agent_operations ("
                            "operation_id VARCHAR PRIMARY KEY, "
                            "session_id VARCHAR NOT NULL, "
                            "kind VARCHAR NOT NULL CHECK (kind IN ('create_section', 'upsert_project_environment')), "
                            "status VARCHAR NOT NULL, "
                            "payload TEXT NOT NULL, "
                            "tool_call_id VARCHAR NOT NULL, "
                            "result TEXT, error_code VARCHAR, error_message TEXT, "
                            "created_at DATETIME NOT NULL, decided_at DATETIME, "
                            "claimed_at DATETIME, model VARCHAR, prompt_version VARCHAR)"
                        )
                    )
                agent_store.upgrade_operation_kinds(engine)
                with engine.connect() as conn:
                    schema = conn.execute(
                        text(
                            "SELECT sql FROM sqlite_master "
                            "WHERE type='table' AND name='agent_operations'"
                        )
                    ).scalar()
                self.assertIn("'update_version_scope'", schema)
            finally:
                engine.dispose()


if __name__ == '__main__':
    unittest.main()
