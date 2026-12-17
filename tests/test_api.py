'''FastAPI HTTP 层的端到端测试。

覆盖入口层自己负责的部分：路由、请求形状、actor 头、错误映射，以及通过
模块门面走通一条完整流程。业务规则由各模块自己的测试覆盖。
'''

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from stsd.api import create_app
from stsd.config import get_engine
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)
from tests.auth_helpers import register_and_login


class ApiTest(unittest.TestCase):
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
        self.headers, user = register_and_login(
            self.client, 'Alice', 'alice@example.com'
        )
        self.client.headers.update(self.headers)
        self.user_id = user['user_id']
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
        section = self.client.post(
            f'/api/projects/{self.project_id}/library/sections',
            headers=self.headers,
            json={'name': '模块', 'parent_id': None},
        ).json()
        self.section_id = section['node_id']
        testpoint = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': self.section_id,
                'name': '绑定测试',
                'proj_ver': 'v1.0',
                'description': '登录流程',
            },
        ).json()
        self.testpoint_id = testpoint['node_id']

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def implementation_payload(self) -> dict:
        main_file = 'tests/test_api.py'
        files = {
            main_file: (
                'import os\n'
                '\n'
                'def test_binding():\n'
                '    assert os.environ["STSD_BASE_URL"] == '
                '"http://example.test"\n'
            )
        }
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version=(
                f'{sys.version_info.major}.{sys.version_info.minor}'
            ),
            main_file=main_file,
            inputs=('base_url',),
        )
        return {
            'implementation': implementation.to_dict(),
            'files': files,
        }

    def freeze_revision(self, revision_ver: int = 1) -> None:
        response = self.client.put(
            f'/api/library/testpoints/{self.testpoint_id}'
            f'/revisions/{revision_ver}/implementation',
            headers=self.headers,
            json=self.implementation_payload(),
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(
            f'/api/library/testpoints/{self.testpoint_id}'
            f'/revisions/{revision_ver}/freeze',
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)

    def create_locked_task(self) -> str:
        response = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers,
            json={'project_version': 'v1.0', 'title': '回归'},
        )
        self.assertEqual(response.status_code, 201, response.text)
        task_id = response.json()['task_id']
        response = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/items',
            headers=self.headers,
            json={'testpoint_ids': [self.testpoint_id]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/lock',
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return task_id

    # ------------------------------------------------------------------
    # 入口层自身
    # ------------------------------------------------------------------
    def test_health_and_openapi(self) -> None:
        response = self.client.get('/api/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})

        schema = self.client.get('/openapi.json').json()
        self.assertIn(
            '/api/projects/{project_id}/tasks/{task_id}/start',
            schema['paths'],
        )

    def test_actor_and_validation_errors(self) -> None:
        no_actor = self.client.post('/api/users', json={'name': 'NoActor'})
        self.assertEqual(no_actor.status_code, 422)
        self.assertEqual(
            no_actor.json()['error']['code'], 'INVALID_ARGUMENT'
        )
        no_auth = self.client.get(
            f'/api/projects/{self.project_id}',
            headers={'Authorization': ''},
        )
        self.assertEqual(no_auth.status_code, 401)
        self.assertEqual(no_auth.json()['error']['code'], 'UNAUTHORIZED')

        bad_body = self.client.post(
            '/api/projects', headers=self.headers, json={'name': ''}
        )
        self.assertEqual(bad_body.status_code, 422)
        self.assertEqual(
            bad_body.json()['error']['code'], 'INVALID_ARGUMENT'
        )

        extra_field = self.client.post(
            '/api/users',
            json={'name': 'Alice', 'typo': True},
        )
        self.assertEqual(extra_field.status_code, 422)
        self.assertEqual(
            extra_field.json()['error']['code'], 'INVALID_ARGUMENT'
        )

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------
    def test_access_reads_and_conflicts(self) -> None:
        project = self.client.get(
            f'/api/projects/{self.project_id}'
        )
        self.assertEqual(project.status_code, 200)
        self.assertEqual(project.json()['name'], 'Demo')

        versions = self.client.get(
            f'/api/projects/{self.project_id}/versions'
        )
        self.assertEqual(versions.json(), ['v1.0'])
        version = self.client.get(
            f'/api/projects/{self.project_id}/versions/v1.0'
        )
        self.assertEqual(version.json()['docs'][0]['kind'], 'requirements')

        projects = self.client.get(f'/api/users/{self.user_id}/projects')
        self.assertEqual(
            [item['project_id'] for item in projects.json()],
            [self.project_id],
        )

        added = self.client.post(
            f'/api/projects/{self.project_id}/members',
            headers=self.headers,
            json={'user_id': self.user_id},
        )
        self.assertEqual(added.status_code, 201, added.text)
        duplicate = self.client.post(
            f'/api/projects/{self.project_id}/members',
            headers=self.headers,
            json={'user_id': self.user_id},
        )
        self.assertEqual(duplicate.status_code, 201, duplicate.text)
        members = self.client.get(
            f'/api/projects/{self.project_id}/members'
        )
        self.assertEqual(len(members.json()), 1)
        self.assertEqual(members.json()[0]['name'], 'Alice')

        projects = self.client.get(f'/api/users/{self.user_id}/projects')
        self.assertEqual(len(projects.json()), 1)

        duplicate_version = self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={'proj_ver': 'v1.0', 'docs': []},
        )
        self.assertEqual(duplicate_version.status_code, 409)
        self.assertEqual(
            duplicate_version.json()['error']['code'],
            'DUPLICATE_PROJECT_VERSION',
        )

        missing = self.client.get('/api/projects/missing')
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(
            missing.json()['error']['code'], 'PROJECT_NOT_FOUND'
        )

    # ------------------------------------------------------------------
    # 用例库
    # ------------------------------------------------------------------
    def test_version_document_routes(self) -> None:
        openapi = (
            '{"openapi": "3.0.3", "info": {"title": "Demo", "version": "1"},'
            ' "paths": {}}'
        )
        created = self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={
                'proj_ver': 'v2.0',
                'docs': [
                    {'kind': 'requirements', 'text': '需求一', 'name': 'R1'},
                    {'kind': 'openapi', 'text': openapi, 'name': 'OA1'},
                ],
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        docs = created.json()['docs']
        self.assertEqual(len(docs), 2)
        self.assertTrue(all(doc['doc_id'] for doc in docs))

        listed = self.client.get(
            f'/api/projects/{self.project_id}/versions/v2.0/documents'
        )
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(len(listed.json()), 2)
        self.assertNotIn('text', listed.json()[0])

        doc_id = docs[0]['doc_id']
        single = self.client.get(
            f'/api/projects/{self.project_id}/versions/v2.0'
            f'/documents/{doc_id}'
        )
        self.assertEqual(single.status_code, 200, single.text)
        self.assertEqual(single.json()['text'], '需求一')

        added = self.client.post(
            f'/api/projects/{self.project_id}/versions/v2.0/documents',
            headers=self.headers,
            json={'kind': 'requirements', 'text': '需求二', 'name': 'R2'},
        )
        self.assertEqual(added.status_code, 201, added.text)
        self.assertEqual(len(added.json()['docs']), 3)

        updated = self.client.put(
            f'/api/projects/{self.project_id}/versions/v2.0'
            f'/documents/{doc_id}',
            headers=self.headers,
            json={'text': '需求一改', 'name': 'R1-new'},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(
            updated.json()['docs'][0]['name'], 'R1-new'
        )

        duplicate = self.client.put(
            f'/api/projects/{self.project_id}/versions/v2.0/documents',
            headers=self.headers,
            json={
                'docs': [
                    {'kind': 'requirements', 'text': 'A', 'doc_id': 'same'},
                    {'kind': 'requirements', 'text': 'B', 'doc_id': 'same'},
                ]
            },
        )
        self.assertEqual(duplicate.status_code, 422, duplicate.text)

        removed = self.client.delete(
            f'/api/projects/{self.project_id}/versions/v2.0'
            f'/documents/{doc_id}',
            headers=self.headers,
        )
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(len(removed.json()['docs']), 2)

        missing = self.client.get(
            f'/api/projects/{self.project_id}/versions/v2.0'
            '/documents/missing'
        )
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(
            missing.json()['error']['code'], 'DOCUMENT_NOT_FOUND'
        )

        too_long = self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={
                'proj_ver': 'v3.0',
                'docs': [{'kind': 'requirements', 'text': 'a' * 20001}],
            },
        )
        self.assertEqual(too_long.status_code, 422, too_long.text)
        self.assertEqual(
            too_long.json()['error']['code'], 'INVALID_ARGUMENT'
        )

    def test_library_revision_flow(self) -> None:
        tree = self.client.get(
            f'/api/projects/{self.project_id}/library/tree',
            params={'section_id': self.section_id},
        )
        self.assertEqual(tree.status_code, 200)
        self.assertEqual(tree.json()[0]['node_type'], 'testpoint')

        detail = self.client.get(
            f'/api/library/testpoints/{self.testpoint_id}/revisions/1'
        )
        self.assertEqual(detail.json()['status'], 'draft')
        self.assertEqual(detail.json()['description'], '登录流程')

        self.freeze_revision()
        latest = self.client.get(
            f'/api/library/testpoints/{self.testpoint_id}/revisions/latest'
        )
        self.assertEqual(latest.json()['status'], 'frozen')
        self.assertEqual(latest.json()['revision_ver'], 1)

        files = self.client.get(
            f'/api/library/testpoints/{self.testpoint_id}'
            '/revisions/1/files'
        )
        self.assertEqual(files.status_code, 200)
        self.assertIn('tests/test_api.py', files.json())

        revised = self.client.post(
            f'/api/library/testpoints/{self.testpoint_id}/revisions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'name': '绑定测试（修订）',
                'description': '',
            },
        )
        self.assertEqual(revised.status_code, 201, revised.text)
        self.assertEqual(revised.json()['revision_ver'], 2)
        self.assertEqual(revised.json()['status'], 'draft')

        invalid = self.client.put(
            f'/api/library/testpoints/{self.testpoint_id}'
            '/revisions/2/implementation',
            headers=self.headers,
            json={'implementation': {'kind': 'pytest'}, 'files': {}},
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(
            invalid.json()['error']['code'], 'INVALID_IMPLEMENTATION'
        )

    def test_deleted_testpoint_keeps_revisions_readable(self) -> None:
        self.freeze_revision()
        deleted = self.client.delete(
            f'/api/library/nodes/{self.testpoint_id}',
            headers=self.headers,
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(deleted.json(), [self.testpoint_id])

        tree = self.client.get(
            f'/api/projects/{self.project_id}/library/tree',
            params={'section_id': self.section_id},
        )
        self.assertEqual(tree.json(), [])

        detail = self.client.get(
            f'/api/library/testpoints/{self.testpoint_id}/revisions/1'
        )
        self.assertEqual(detail.status_code, 200)
        self.assertTrue(detail.json()['testpoint_deleted'])

        rejected = self.client.post(
            f'/api/library/testpoints/{self.testpoint_id}/revisions',
            headers=self.headers,
            json={'proj_ver': 'v1.0', 'name': '删除后修订'},
        )
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()['error']['code'], 'NODE_DELETED')

    # ------------------------------------------------------------------
    # Task、执行与结果
    # ------------------------------------------------------------------
    def test_task_execution_flow(self) -> None:
        self.freeze_revision()
        task_id = self.create_locked_task()

        listed = self.client.get(
            f'/api/projects/{self.project_id}/tasks'
        )
        self.assertEqual(len(listed.json()), 1)
        self.assertEqual(listed.json()[0]['task_id'], task_id)

        task = self.client.get(
            f'/api/projects/{self.project_id}/tasks/{task_id}'
        )
        self.assertEqual(task.json()['status'], 'LOCKED')
        self.assertEqual(len(task.json()['items']), 1)

        started = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/start',
            headers=self.headers,
        )
        self.assertEqual(started.status_code, 202, started.text)

        self.assertTrue(self.app.state.context.executor.run_once())

        runs = self.client.get(
            '/api/results/runs', params={'task_id': task_id}
        )
        self.assertEqual(len(runs.json()), 1)
        self.assertEqual(runs.json()[0]['counts']['passed'], 1)

        run = self.client.get(
            f'/api/results/runs/{runs.json()[0]["run_id"]}'
        )
        self.assertEqual(run.status_code, 200)
        self.assertEqual(run.json()['results'][0]['status'], 'passed')

    def test_task_accepts_project_version_verbatim(self) -> None:
        '''任务保存 Access 的版本标识，不改写版本格式。'''
        version = self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={'proj_ver': '123', 'docs': []},
        )
        self.assertEqual(version.status_code, 201, version.text)
        created = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers,
            json={'project_version': '123', 'title': '原样版本'},
        )
        self.assertEqual(created.status_code, 201, created.text)
        detail = self.client.get(
            f'/api/projects/{self.project_id}/tasks'
            f'/{created.json()["task_id"]}'
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()['project_version'], '123')

    def test_task_edit_and_rename(self) -> None:
        self.freeze_revision()
        created = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers,
            json={'project_version': 'v1.0', 'title': '初始'},
        )
        task_id = created.json()['task_id']

        renamed = self.client.patch(
            f'/api/projects/{self.project_id}/tasks/{task_id}',
            headers=self.headers,
            json={'title': '改名'},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()['title'], '改名')

        added = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/items',
            headers=self.headers,
            json={'testpoint_ids': [self.testpoint_id]},
        )
        self.assertEqual(len(added.json()['added']), 1)

        removed = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/items/remove',
            headers=self.headers,
            json={'testpoint_ids': [self.testpoint_id]},
        )
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(removed.json()['removed'], [self.testpoint_id])

        empty = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/lock'
        )
        self.assertEqual(empty.status_code, 409)
        self.assertEqual(empty.json()['error']['code'], 'EMPTY_TASK')

    def test_task_errors(self) -> None:
        draft = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers,
            json={'project_version': 'v1.0', 'title': '草稿'},
        ).json()
        not_locked = self.client.post(
            f'/api/projects/{self.project_id}/tasks'
            f'/{draft["task_id"]}/start',
            headers=self.headers,
        )
        self.assertEqual(not_locked.status_code, 409)
        self.assertEqual(
            not_locked.json()['error']['code'], 'TASK_NOT_LOCKED'
        )

        empty = self.client.post(
            f'/api/projects/{self.project_id}/tasks'
            f'/{draft["task_id"]}/lock'
        )
        self.assertEqual(empty.status_code, 409)
        self.assertEqual(empty.json()['error']['code'], 'EMPTY_TASK')

        missing = self.client.post(
            f'/api/projects/{self.project_id}/tasks/missing/start',
            headers=self.headers,
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()['error']['code'], 'TASK_NOT_FOUND')

    def test_trial_revision(self) -> None:
        revised = self.client.post(
            f'/api/library/testpoints/{self.testpoint_id}/revisions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'name': '绑定测试（修订）',
                'description': '',
            },
        )
        self.assertEqual(revised.status_code, 201, revised.text)
        self.assertEqual(revised.json()['revision_ver'], 2)

        response = self.client.put(
            f'/api/library/testpoints/{self.testpoint_id}'
            '/revisions/2/implementation',
            headers=self.headers,
            json=self.implementation_payload(),
        )
        self.assertEqual(response.status_code, 200, response.text)

        trial = self.client.post(
            f'/api/library/testpoints/{self.testpoint_id}'
            '/revisions/2/trial',
            headers=self.headers,
        )
        self.assertEqual(trial.status_code, 200, trial.text)
        self.assertEqual(trial.json()['status'], 'passed')

        runs = self.client.get('/api/results/runs')
        self.assertEqual(runs.json(), [])


if __name__ == '__main__':
    unittest.main()
