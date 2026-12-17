'''修订来源、模型/提示词版本、AI 初稿快照与人工审改留痕测试。'''

from __future__ import annotations

import json
import os
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text

from stsd.agent.command import OperationDecision, ResolveOperations, StartSession
from stsd.agent.context import SYSTEM_PROMPT_VERSION
from stsd.agent.ports import LLMCompleted, LLMEvent, LLMRequest, LLMToolCall
from stsd.agent import store as agent_store
from stsd.api.app import create_app
from stsd.config import get_engine
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import package_from_files
from tests.auth_helpers import (
    add_project_member,
    register_and_login,
)


def _impl_payload(code: str) -> tuple[dict, dict[str, str]]:
    files = {'test_case.py': code}
    source = package_from_files(files)
    implementation = {
        'kind': 'pytest',
        'requirements': {'python_version': '3.14', 'pip': []},
        'runtime_spec': {'main_file': 'test_case.py'},
        'inputs': ['base_url'],
        'source': source.to_dict(),
    }
    return implementation, files


class _ScriptedLLM:
    def __init__(self, turns: list[LLMCompleted]) -> None:
        self._turns = list(turns)

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        if not self._turns:
            yield LLMCompleted(text='done', model='deepseek-chat')
            return
        yield self._turns.pop(0)


class ProvenanceAndEditsTest(unittest.TestCase):
    def _create_client(self, llm: _ScriptedLLM | None = None):
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        env = patch.dict(
            os.environ,
            {
                'STSD_WORK_ROOT': str(base / 'exec'),
                'STSD_RUNTIME': 'local',
            },
        )
        env.start()
        engine = get_engine(f'sqlite:///{base / "provenance.db"}')
        app = create_app(
            engine=engine,
            file_store=LocalFileStore(base / 'files'),
            llm=llm,
            start_worker=False,
        )
        client = TestClient(app)
        client.__enter__()

        headers, owner = register_and_login(
            client, 'Alice', 'alice@example.com'
        )
        client.headers.update(headers)
        project = client.post(
            '/api/projects',
            headers=headers,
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
        )
        self.assertEqual(project.status_code, 201, project.text)
        project_id = project.json()['project_id']

        ver = client.post(
            f'/api/projects/{project_id}/versions',
            headers=headers,
            json={
                'proj_ver': 'v1.0',
                'docs': [
                    {
                        'kind': 'requirements',
                        'name': 'req.md',
                        'text': '# REQ-01 创建订单',
                    }
                ],
            },
        )
        self.assertEqual(ver.status_code, 201, ver.text)

        sec = client.post(
            f'/api/projects/{project_id}/library/sections',
            headers=headers,
            json={'name': '订单模块'},
        )
        self.assertEqual(sec.status_code, 201, sec.text)
        section_id = sec.json()['node_id']

        reviewer_headers, reviewer = add_project_member(
            client, project_id, headers, 'reviewer-2', 'reviewer@example.com'
        )
        auditor_headers, auditor = add_project_member(
            client, project_id, headers, 'auditor-3', 'auditor@example.com'
        )
        qa_headers, qa = add_project_member(
            client, project_id, headers, 'qa-lead', 'qa@example.com'
        )
        actors = {
            'owner': owner,
            'headers': headers,
            'reviewer': reviewer,
            'reviewer_headers': reviewer_headers,
            'auditor': auditor,
            'auditor_headers': auditor_headers,
            'qa': qa,
            'qa_headers': qa_headers,
        }

        def cleanup() -> None:
            client.__exit__(None, None, None)
            engine.dispose()
            env.stop()
            tmp.cleanup()

        self.addCleanup(cleanup)
        return app, client, project_id, section_id, headers, actors

    def test_manual_revision_provenance_edits_and_freeze(self) -> None:
        _app, client, project_id, section_id, headers, actors = (
            self._create_client()
        )
        created = client.post(
            f'/api/projects/{project_id}/library/testpoints',
            headers=headers,
            json={
                'section_id': section_id,
                'name': '手动用例',
                'proj_ver': 'v1.0',
                'description': '初始说明',
                'requirements': [{'req_id': 'REQ-01'}],
                'spec': {'category': 'normal', 'expected': 'HTTP 200'},
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        node = created.json()
        self.assertEqual(node['latest_revision_source'], 'manual')
        tp_id = node['node_id']

        detail = client.get(f'/api/library/testpoints/{tp_id}/revisions/1').json()
        self.assertEqual(detail['provenance']['source'], 'manual')
        self.assertIsNone(detail['provenance']['model'])
        self.assertIsNone(detail['provenance']['prompt_version'])
        self.assertEqual(detail['provenance']['edits'], [])
        self.assertIsNone(detail['ai_baseline'])

        # 原地编辑：只修改 expected
        updated = client.put(
            f'/api/library/testpoints/{tp_id}/revisions/1',
            headers=actors['reviewer_headers'],
            json={
                'name': '手动用例',
                'description': '初始说明',
                'requirements': [{'req_id': 'REQ-01'}],
                'spec': {'category': 'normal', 'expected': 'HTTP 201'},
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        body = updated.json()
        self.assertEqual(body['provenance']['source'], 'manual')
        self.assertEqual(len(body['provenance']['edits']), 1)
        self.assertEqual(
            body['provenance']['edits'][0]['actor_id'],
            actors['reviewer']['user_id'],
        )
        self.assertEqual(body['provenance']['edits'][0]['fields'], ['spec.expected'])

        # 幂等保存（无实质变更）不追加空修改记录
        noop = client.put(
            f'/api/library/testpoints/{tp_id}/revisions/1',
            headers=actors['reviewer_headers'],
            json={
                'name': '手动用例',
                'description': '初始说明',
                'requirements': [{'req_id': 'REQ-01'}],
                'spec': {'category': 'normal', 'expected': 'HTTP 201'},
            },
        )
        self.assertEqual(noop.status_code, 200)
        self.assertEqual(len(noop.json()['provenance']['edits']), 1)

        # 保存实现 + 冻结
        impl, files = _impl_payload('def test_manual():\n    assert True\n')
        saved = client.put(
            f'/api/library/testpoints/{tp_id}/revisions/1/implementation',
            headers=headers,
            json={'implementation': impl, 'files': files},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(len(saved.json()['provenance']['edits']), 2)
        self.assertEqual(saved.json()['provenance']['edits'][1]['fields'], ['implementation'])

        frozen = client.post(
            f'/api/library/testpoints/{tp_id}/revisions/1/freeze',
            headers=actors['auditor_headers'],
        )
        self.assertEqual(frozen.status_code, 200, frozen.text)
        f_prov = frozen.json()['provenance']
        self.assertEqual(
            f_prov['frozen_by'], actors['auditor']['user_id']
        )
        self.assertIsNotNone(f_prov['frozen_at'])

    def test_agent_generation_ai_baseline_and_human_edit_flow(self) -> None:
        ai_code = 'def test_order_create():\n    assert 201 == 201\n'
        human_code = 'def test_order_create():\n    assert 201 == 201\n    assert "id" in {"id": 1}\n'

        llm = _ScriptedLLM([])
        app, client, project_id, section_id, headers, actors = (
            self._create_client(llm=llm)
        )
        owner_id = actors['owner']['user_id']

        # 第 1 轮：Agent 提出 add_testpoint
        llm._turns = [
            LLMCompleted(
                text='我为你生成了一条创建订单的候选用例。',
                tool_calls=(
                    LLMToolCall(
                        call_id='call_add_1',
                        name='add_testpoint',
                        arguments=json.dumps(
                            {
                                'section_id': section_id,
                                'proj_ver': 'v1.0',
                                'name': 'AI 生成创建订单',
                                'description': '验证合法订单创建',
                                'requirements': [
                                    {'req_id': 'REQ-01', 'title': '创建订单'}
                                ],
                                'spec': {
                                    'category': 'normal',
                                    'priority': 'P0',
                                    'endpoint': 'POST /api/orders',
                                    'expected': '返回 201',
                                },
                            },
                            ensure_ascii=False,
                        ),
                    ),
                ),
                model='deepseek-chat-v3',
            ),
        ]

        session = app.state.context.agent.start_session(
            StartSession(
                actor_id=owner_id,
                project_id=project_id,
                prompt='请按 REQ-01 生成订单用例',
            )
        )
        self.assertEqual(len(session.operations), 1)
        op_add = session.operations[0]
        self.assertEqual(op_add.model, 'deepseek-chat-v3')
        self.assertEqual(op_add.prompt_version, SYSTEM_PROMPT_VERSION)

        # 批准 add_testpoint 后，续跑轮让模型不发起新调用
        llm._turns = [LLMCompleted(text='已入库。', model='deepseek-chat-v3')]
        resolved = app.state.context.agent.resolve_operations(
            ResolveOperations(
                actor_id=owner_id,
                session_id=session.session_id,
                decisions=[
                    OperationDecision(operation_id=op_add.operation_id, action='approve')
                ],
            )
        )
        approved_op = next(
            op for op in resolved.operations if op.operation_id == op_add.operation_id
        )
        tp_id = approved_op.result['testpoint_id']

        # 检查树投影和修订详情
        tree = client.get(
            f'/api/projects/{project_id}/library/tree',
            params={'section_id': section_id},
        ).json()
        self.assertEqual(tree[0]['latest_revision_source'], 'ai')

        detail = client.get(f'/api/library/testpoints/{tp_id}/revisions/1').json()
        self.assertEqual(detail['created_by'], owner_id)
        self.assertEqual(detail['provenance']['source'], 'ai')
        self.assertEqual(detail['provenance']['model'], 'deepseek-chat-v3')
        self.assertEqual(detail['provenance']['prompt_version'], SYSTEM_PROMPT_VERSION)
        self.assertEqual(detail['provenance']['agent_session_id'], session.session_id)
        self.assertEqual(detail['provenance']['agent_operation_id'], op_add.operation_id)
        self.assertIsNotNone(detail['provenance']['generated_at'])
        self.assertEqual(detail['ai_baseline']['name'], 'AI 生成创建订单')
        self.assertEqual(detail['ai_baseline']['spec']['expected'], '返回 201')
        self.assertIsNone(detail['ai_baseline']['implementation_files'])

        # 第 2 轮：Agent 补全 set_implementation（仍属于 AI 初始生成，不应标成 ai_edited）
        from stsd.agent.command import Chat

        llm._turns = [
            LLMCompleted(
                text='我为你补全了 pytest 实现。',
                tool_calls=(
                    LLMToolCall(
                        call_id='call_impl_1',
                        name='set_implementation',
                        arguments=json.dumps(
                            {
                                'testpoint_id': tp_id,
                                'revision_ver': 1,
                                'implementation': {
                                    'kind': 'pytest',
                                    'requirements': {'python_version': '3.14', 'pip': []},
                                    'runtime_spec': {'main_file': 'test_case.py'},
                                },
                                'files': {'test_case.py': ai_code},
                            },
                            ensure_ascii=False,
                        ),
                    ),
                ),
                model='deepseek-chat-v3',
            ),
        ]
        session2 = app.state.context.agent.chat(
            Chat(
                actor_id=owner_id,
                session_id=session.session_id,
                prompt='请补充 pytest 代码',
            )
        )
        op_impl = next(op for op in session2.operations if op.status == 'pending')
        llm._turns = [LLMCompleted(text='实现已写入。', model='deepseek-chat-v3')]
        app.state.context.agent.resolve_operations(
            ResolveOperations(
                actor_id=owner_id,
                session_id=session.session_id,
                decisions=[
                    OperationDecision(operation_id=op_impl.operation_id, action='approve')
                ],
            )
        )

        after_ai_impl = client.get(
            f'/api/library/testpoints/{tp_id}/revisions/1'
        ).json()
        self.assertEqual(after_ai_impl['provenance']['source'], 'ai')
        self.assertEqual(after_ai_impl['provenance']['edits'], [])
        self.assertEqual(
            after_ai_impl['ai_baseline']['implementation_files'],
            {'test_case.py': ai_code},
        )

        # 人工审改要素 + 改写代码
        edited = client.put(
            f'/api/library/testpoints/{tp_id}/revisions/1',
            headers=actors['qa_headers'],
            json={
                'name': 'AI 生成创建订单',
                'description': '验证合法订单创建与返回体校验',
                'requirements': [
                    {'req_id': 'REQ-01', 'title': '创建订单'},
                    {'req_id': 'REQ-02', 'title': '订单号唯一'},
                ],
                'spec': {
                    'category': 'normal',
                    'priority': 'P0',
                    'endpoint': 'POST /api/orders',
                    'expected': '返回 201 且响应包含 order_id',
                },
            },
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        edited_body = edited.json()
        self.assertEqual(edited_body['provenance']['source'], 'ai_edited')
        self.assertEqual(
            edited_body['provenance']['edits'][0]['fields'],
            ['description', 'requirements', 'spec.expected'],
        )
        # ai_baseline 保持原样
        self.assertEqual(edited_body['ai_baseline']['spec']['expected'], '返回 201')
        self.assertEqual(len(edited_body['ai_baseline']['requirements']), 1)

        impl_human, files_human = _impl_payload(human_code)
        edited_code = client.put(
            f'/api/library/testpoints/{tp_id}/revisions/1/implementation',
            headers=actors['qa_headers'],
            json={'implementation': impl_human, 'files': files_human},
        )
        self.assertEqual(edited_code.status_code, 200, edited_code.text)
        self.assertEqual(
            edited_code.json()['ai_baseline']['implementation_files'],
            {'test_case.py': ai_code},
        )
        self.assertEqual(len(edited_code.json()['provenance']['edits']), 2)
        self.assertEqual(
            edited_code.json()['provenance']['edits'][1]['fields'],
            ['implementation'],
        )

        tree_after = client.get(
            f'/api/projects/{project_id}/library/tree',
            params={'section_id': section_id},
        ).json()
        self.assertEqual(tree_after[0]['latest_revision_source'], 'ai_edited')

    def test_manual_testpoint_with_ai_implementation_follows_plan_a(self) -> None:
        ai_code = 'def test_ai_assisted():\n    assert 1 == 1\n'
        llm = _ScriptedLLM([])
        app, client, project_id, section_id, headers, actors = (
            self._create_client(llm=llm)
        )
        owner_id = actors['owner']['user_id']

        created = client.post(
            f'/api/projects/{project_id}/library/testpoints',
            headers=headers,
            json={
                'section_id': section_id,
                'name': '手工定义用例',
                'proj_ver': 'v1.0',
                'description': '人工先建点',
            },
        )
        tp_id = created.json()['node_id']

        llm._turns = [
            LLMCompleted(
                text='为你生成代码。',
                tool_calls=(
                    LLMToolCall(
                        call_id='call_impl_manual',
                        name='set_implementation',
                        arguments=json.dumps(
                            {
                                'testpoint_id': tp_id,
                                'revision_ver': 1,
                                'implementation': {
                                    'kind': 'pytest',
                                    'requirements': {'python_version': '3.14', 'pip': []},
                                    'runtime_spec': {'main_file': 'test_case.py'},
                                },
                                'files': {'test_case.py': ai_code},
                            },
                            ensure_ascii=False,
                        ),
                    ),
                ),
                model='claude-sonnet-4',
            ),
        ]
        session = app.state.context.agent.start_session(
            StartSession(
                actor_id=owner_id,
                project_id=project_id,
                prompt='帮这个用例写 pytest 代码',
            )
        )
        op_impl = session.operations[0]
        llm._turns = [LLMCompleted(text='完成', model='claude-sonnet-4')]
        app.state.context.agent.resolve_operations(
            ResolveOperations(
                actor_id=owner_id,
                session_id=session.session_id,
                decisions=[
                    OperationDecision(operation_id=op_impl.operation_id, action='approve')
                ],
            )
        )

        detail = client.get(f'/api/library/testpoints/{tp_id}/revisions/1').json()
        self.assertEqual(detail['provenance']['source'], 'ai_edited')
        self.assertEqual(detail['provenance']['model'], 'claude-sonnet-4')
        self.assertEqual(detail['provenance']['prompt_version'], SYSTEM_PROMPT_VERSION)
        self.assertEqual(
            detail['ai_baseline']['implementation_files'],
            {'test_case.py': ai_code},
        )

    def test_legacy_sqlite_schema_upgrades_add_new_columns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = get_engine(f'sqlite:///{Path(tmp) / "legacy.db"}')
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            'CREATE TABLE testpoint_revisions ('
                            'testpoint_id VARCHAR NOT NULL, '
                            'revision_ver INTEGER NOT NULL, '
                            'name VARCHAR NOT NULL, '
                            'description TEXT NOT NULL, '
                            'implementation TEXT, '
                            'proj_ver VARCHAR NOT NULL, '
                            'status VARCHAR NOT NULL, '
                            'created_at DATETIME NOT NULL, '
                            'created_by VARCHAR NOT NULL, '
                            'PRIMARY KEY (testpoint_id, revision_ver))'
                        )
                    )
                    conn.execute(
                        text(
                            'CREATE TABLE agent_operations ('
                            'operation_id VARCHAR PRIMARY KEY, '
                            'session_id VARCHAR NOT NULL, '
                            'kind VARCHAR NOT NULL, '
                            'status VARCHAR NOT NULL, '
                            'payload TEXT NOT NULL, '
                            'tool_call_id VARCHAR NOT NULL, '
                            'result TEXT, '
                            'error_code VARCHAR, '
                            'error_message TEXT, '
                            'created_at DATETIME NOT NULL, '
                            'decided_at DATETIME, '
                            'claimed_at DATETIME)'
                        )
                    )
                library_orm.upgrade_schema(engine)
                library_orm.upgrade_schema(engine)
                agent_store.upgrade_schema(engine)
                agent_store.upgrade_schema(engine)
                with engine.connect() as conn:
                    rev_cols = {
                        row[1]
                        for row in conn.execute(
                            text('PRAGMA table_info(testpoint_revisions)')
                        )
                    }
                    op_cols = {
                        row[1]
                        for row in conn.execute(
                            text('PRAGMA table_info(agent_operations)')
                        )
                    }
                self.assertIn('provenance_json', rev_cols)
                self.assertIn('ai_baseline_json', rev_cols)
                self.assertIn('model', op_cols)
                self.assertIn('prompt_version', op_cols)
            finally:
                engine.dispose()


if __name__ == '__main__':
    unittest.main()
