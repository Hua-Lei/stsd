'''测试点需求关联、结构化规格与草稿原地更新的端到端测试。'''

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text

from stsd.agent.context import render_revision
from stsd.agent.records import RevisionDetail as AgentRevisionDetail
from stsd.agent.tools import ToolArgumentError, prepare_write_arguments
from stsd.api.app import create_app
from stsd.config import get_engine
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import package_from_files
from tests.auth_helpers import register_and_login


def _pytest_impl_payload() -> tuple[dict, dict[str, str]]:
    files = {
        'test_sample.py': 'def test_ok():\n    assert 1 + 1 == 2\n',
    }
    source = package_from_files(files)
    implementation = {
        'kind': 'pytest',
        'requirements': {'python_version': '3.14', 'pip': []},
        'runtime_spec': {'main_file': 'test_sample.py'},
        'inputs': ['base_url'],
        'source': source.to_dict(),
    }
    return implementation, files


class RequirementsAndSpecApiTest(unittest.TestCase):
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
        self.engine = get_engine(f'sqlite:///{base / "library.db"}')
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / 'files'),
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
        )
        self.assertEqual(project.status_code, 201, project.text)
        self.project_id = project.json()['project_id']

        for ver in ('v1.0', 'v1.1'):
            resp = self.client.post(
                f'/api/projects/{self.project_id}/versions',
                headers=self.headers,
                json={
                    'proj_ver': ver,
                    'docs': [
                        {
                            'kind': 'requirements',
                            'name': f'req-{ver}.md',
                            'text': f'# 需求 {ver}\n- REQ-01 创建订单',
                        }
                    ],
                },
            )
            self.assertEqual(resp.status_code, 201, resp.text)

        sec = self.client.post(
            f'/api/projects/{self.project_id}/library/sections',
            headers=self.headers,
            json={'name': '订单模块'},
        )
        self.assertEqual(sec.status_code, 201, sec.text)
        self.section_id = sec.json()['node_id']

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    def test_add_testpoint_with_requirements_and_spec_and_tree_projection(
        self,
    ) -> None:
        resp = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': self.section_id,
                'name': '创建订单成功',
                'proj_ver': 'v1.0',
                'description': '正常创建订单',
                'requirements': [
                    {
                        'req_id': 'REQ-01',
                        'doc_id': 'unverified-doc-id',
                        'title': '创建订单',
                        'excerpt': '合法参数提交后返回 201',
                    },
                    # 重复 (req_id, doc_id) 应自动去重
                    {
                        'req_id': 'REQ-01',
                        'doc_id': 'unverified-doc-id',
                        'title': '重复',
                    },
                    {'req_id': 'REQ-02'},
                ],
                'spec': {
                    'category': 'normal',
                    'priority': 'P0',
                    'endpoint': 'POST /api/orders',
                    'preconditions': '已登录普通用户',
                    'request_params': '{"item_id": "i1", "qty": 1}',
                    'expected': 'HTTP 201，返回 order_id',
                    'cleanup': '调用 DELETE /api/orders/{id}',
                },
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        node = resp.json()
        self.assertEqual(node['requirement_ids'], ['REQ-01', 'REQ-02'])
        self.assertEqual(node['category'], 'normal')

        testpoint_id = node['node_id']
        detail = self.client.get(
            f'/api/library/testpoints/{testpoint_id}/revisions/1'
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        body = detail.json()
        self.assertEqual(len(body['requirements']), 2)
        self.assertEqual(body['requirements'][0]['req_id'], 'REQ-01')
        self.assertEqual(
            body['requirements'][0]['doc_id'], 'unverified-doc-id'
        )
        self.assertIsNone(body['requirements'][1]['doc_id'])
        self.assertEqual(body['spec']['category'], 'normal')
        self.assertEqual(body['spec']['priority'], 'P0')
        self.assertEqual(body['spec']['endpoint'], 'POST /api/orders')
        self.assertEqual(body['spec']['cleanup'], '调用 DELETE /api/orders/{id}')

        tree = self.client.get(
            f'/api/projects/{self.project_id}/library/tree',
            params={'section_id': self.section_id},
        )
        self.assertEqual(tree.status_code, 200)
        self.assertEqual(tree.json()[0]['requirement_ids'], ['REQ-01', 'REQ-02'])
        self.assertEqual(tree.json()[0]['category'], 'normal')

    def test_update_draft_in_place_and_reject_frozen(self) -> None:
        created = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': self.section_id,
                'name': '草稿测试点',
                'proj_ver': 'v1.0',
            },
        ).json()
        testpoint_id = created['node_id']

        impl, files = _pytest_impl_payload()
        set_impl = self.client.put(
            f'/api/library/testpoints/{testpoint_id}/revisions/1/implementation',
            headers=self.headers,
            json={'implementation': impl, 'files': files},
        )
        self.assertEqual(set_impl.status_code, 200, set_impl.text)

        # 草稿可原地修改文案、项目版本、需求关联和结构化要素，且保留已有实现
        updated = self.client.put(
            f'/api/library/testpoints/{testpoint_id}/revisions/1',
            headers=self.headers,
            json={
                'name': '草稿测试点（已审改）',
                'description': '补充说明',
                'proj_ver': 'v1.1',
                'requirements': [{'req_id': 'REQ-09', 'title': '权限校验'}],
                'spec': {
                    'category': 'permission',
                    'priority': 'P1',
                    'endpoint': 'DELETE /api/orders/{id}',
                    'preconditions': '普通用户非本人订单',
                    'request_params': '无请求体',
                    'expected': 'HTTP 403',
                    'cleanup': '无需清理',
                },
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        body = updated.json()
        self.assertEqual(body['revision_ver'], 1)
        self.assertEqual(body['name'], '草稿测试点（已审改）')
        self.assertEqual(body['proj_ver'], 'v1.1')
        self.assertIsNotNone(body['implementation'])
        self.assertEqual(body['requirements'][0]['req_id'], 'REQ-09')
        self.assertEqual(body['spec']['category'], 'permission')

        # 冻结后拒绝原地修改（409 REVISION_FROZEN）
        frozen = self.client.post(
            f'/api/library/testpoints/{testpoint_id}/revisions/1/freeze',
            headers=self.headers,
        )
        self.assertEqual(frozen.status_code, 200, frozen.text)

        blocked = self.client.put(
            f'/api/library/testpoints/{testpoint_id}/revisions/1',
            headers=self.headers,
            json={'name': '企图改已冻结版本'},
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()['error']['code'], 'REVISION_FROZEN')

    def test_revise_detects_spec_and_requirements_changes(self) -> None:
        created = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': self.section_id,
                'name': '边界用例',
                'proj_ver': 'v1.0',
                'description': '同描述',
                'requirements': [{'req_id': 'REQ-01'}],
                'spec': {'category': 'boundary', 'expected': 'HTTP 400'},
            },
        ).json()
        testpoint_id = created['node_id']

        # 完全一致时不产生新修订
        same = self.client.post(
            f'/api/library/testpoints/{testpoint_id}/revisions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'name': '边界用例',
                'description': '同描述',
                'requirements': [{'req_id': 'REQ-01'}],
                'spec': {'category': 'boundary', 'expected': 'HTTP 400'},
            },
        )
        self.assertEqual(same.status_code, 201)
        self.assertEqual(same.json()['revision_ver'], 1)

        # 仅改 expected 判据时必须产生 r2
        changed = self.client.post(
            f'/api/library/testpoints/{testpoint_id}/revisions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'name': '边界用例',
                'description': '同描述',
                'requirements': [{'req_id': 'REQ-01'}],
                'spec': {'category': 'boundary', 'expected': 'HTTP 422'},
            },
        )
        self.assertEqual(changed.status_code, 201)
        self.assertEqual(changed.json()['revision_ver'], 2)
        self.assertEqual(changed.json()['spec']['expected'], 'HTTP 422')

    def test_freeze_does_not_hard_require_spec_or_requirements(self) -> None:
        created = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': self.section_id,
                'name': '极简用例',
                'proj_ver': 'v1.0',
            },
        ).json()
        testpoint_id = created['node_id']
        impl, files = _pytest_impl_payload()
        self.client.put(
            f'/api/library/testpoints/{testpoint_id}/revisions/1/implementation',
            headers=self.headers,
            json={'implementation': impl, 'files': files},
        )
        frozen = self.client.post(
            f'/api/library/testpoints/{testpoint_id}/revisions/1/freeze',
            headers=self.headers,
        )
        self.assertEqual(frozen.status_code, 200, frozen.text)
        self.assertEqual(frozen.json()['status'], 'frozen')


class LibrarySchemaUpgradeAndAgentHelpersTest(unittest.TestCase):
    def test_upgrade_schema_adds_columns_to_legacy_table(self) -> None:
        engine = get_engine('sqlite://')
        with engine.begin() as conn:
            conn.execute(
                text(
                    'CREATE TABLE testpoint_revisions ('
                    'testpoint_id VARCHAR PRIMARY KEY, '
                    'revision_ver INTEGER NOT NULL, '
                    'name VARCHAR NOT NULL, '
                    'description TEXT NOT NULL, '
                    'implementation TEXT, '
                    'proj_ver VARCHAR NOT NULL, '
                    'status VARCHAR NOT NULL, '
                    'created_at DATETIME NOT NULL, '
                    'created_by VARCHAR NOT NULL)'
                )
            )
        library_orm.upgrade_schema(engine)
        # 幂等重复调用
        library_orm.upgrade_schema(engine)
        with engine.connect() as conn:
            cols = {
                row[1]
                for row in conn.execute(
                    text('PRAGMA table_info(testpoint_revisions)')
                )
            }
        self.assertIn('requirements_json', cols)
        self.assertIn('spec_json', cols)
        engine.dispose()

    def test_agent_prepare_write_arguments_and_render_revision(self) -> None:
        payload = prepare_write_arguments(
            'add_testpoint',
            {
                'section_id': 'sec-1',
                'proj_ver': 'v1.0',
                'name': '权限校验',
                'requirements': [
                    {'req_id': 'REQ-03', 'doc_id': 'doc-1', 'title': '鉴权'}
                ],
                'spec': {
                    'category': 'permission',
                    'priority': 'p0',
                    'endpoint': 'GET /api/admin',
                    'expected': 'HTTP 403',
                },
            },
        )
        self.assertEqual(payload['requirements'][0]['req_id'], 'REQ-03')
        self.assertEqual(payload['spec']['priority'], 'P0')

        with self.assertRaises(ToolArgumentError):
            prepare_write_arguments(
                'add_testpoint',
                {
                    'section_id': 'sec-1',
                    'proj_ver': 'v1.0',
                    'name': '非法分类',
                    'spec': {'category': 'invalid'},
                },
            )

        rendered = render_revision(
            AgentRevisionDetail(
                testpoint_id='tp-1',
                project_id='p-1',
                revision_ver=1,
                name='权限校验',
                description='',
                implementation=None,
                proj_ver='v1.0',
                status='draft',
                testpoint_deleted=False,
                requirements=({'req_id': 'REQ-03', 'title': '鉴权'},),
                spec={'category': 'permission', 'expected': 'HTTP 403'},
            )
        )
        self.assertIn('REQ-03', rendered)
        self.assertIn('permission', rendered)


if __name__ == '__main__':
    unittest.main()
