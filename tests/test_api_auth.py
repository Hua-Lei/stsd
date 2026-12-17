'''平台鉴权专项测试：令牌、项目成员权限与 Agent SSE 入口。'''

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from stsd.agent.command import StartSession
from stsd.agent.ports import LLMCompleted, LLMRequest
from stsd.api import create_app
from stsd.api.auth import issue_access_token, verify_access_token
from stsd.config import get_engine
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.execution import RevisionResult
from stsd.task.results import RecordTaskResults
from tests.auth_helpers import bearer, register_and_login


def _environment_config() -> dict:
    return {
        'default_env_id': 'default',
        'environments': [
            {
                'id': 'default',
                'name': '默认环境',
                'base_url': 'http://example.test',
            }
        ],
    }


class _SimpleLLM:
    def stream(self, request: LLMRequest):
        yield LLMCompleted(text='ok', model='test')


class ApiAuthTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                'STSD_WORK_ROOT': str(base / 'exec'),
                'STSD_RUNTIME': 'local',
                'STSD_AUTH_SECRET': 'test-auth-secret',
            },
        )
        self._env.start()
        self.engine = get_engine(f'sqlite:///{base / "auth.db"}')
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / 'files'),
            llm=_SimpleLLM(),
            start_worker=False,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()

        self.headers_a, self.user_a = register_and_login(
            self.client, 'Alice', 'alice@example.com'
        )
        self.headers_b, self.user_b = register_and_login(
            self.client, 'Bob', 'bob@example.com'
        )
        self.token_a = self.headers_a['Authorization'].split(' ', 1)[1]

        project = self.client.post(
            '/api/projects',
            headers=self.headers_a,
            json={
                'name': 'Demo',
                'web_config': _environment_config(),
            },
        )
        self.assertEqual(project.status_code, 201, project.text)
        self.project_id = project.json()['project_id']
        self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers_a,
            json={
                'proj_ver': 'v1.0',
                'docs': [{'kind': 'requirements', 'text': '需求'}],
            },
        )
        section = self.client.post(
            f'/api/projects/{self.project_id}/library/sections',
            headers=self.headers_a,
            json={'name': '模块', 'parent_id': None},
        )
        self.assertEqual(section.status_code, 201, section.text)
        self.section_id = section.json()['node_id']
        testpoint = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers_a,
            json={
                'section_id': self.section_id,
                'name': '登录用例',
                'proj_ver': 'v1.0',
                'description': '登录流程',
            },
        )
        self.assertEqual(testpoint.status_code, 201, testpoint.text)
        self.testpoint_id = testpoint.json()['node_id']
        task = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers_a,
            json={'project_version': 'v1.0', 'title': '回归'},
        )
        self.assertEqual(task.status_code, 201, task.text)
        self.task_id = task.json()['task_id']
        self.app.state.context.task.results.record_task_results(
            RecordTaskResults(
                task_id=self.task_id,
                run_id='run-1',
                task_name='回归',
                project_version='v1.0',
                results=(
                    RevisionResult(
                        testpoint_id=self.testpoint_id,
                        revision_ver=1,
                        status='failed',
                        output='boom',
                    ),
                ),
            )
        )
        self.session = self.app.state.context.agent.start_session(
            StartSession(
                actor_id=self.user_a['user_id'],
                project_id=self.project_id,
                prompt='你好',
            )
        )

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    def test_login_and_register_issue_tokens_and_me_works(self) -> None:
        registration = self.client.post(
            '/api/users',
            json={
                'name': 'Carol',
                'password': 'pw-1',
                'email': 'carol@example.com',
            },
        )
        self.assertEqual(registration.status_code, 201, registration.text)
        body = registration.json()
        self.assertEqual(body['token_type'], 'bearer')
        self.assertIn('access_token', body)
        self.assertIsInstance(body['expires_in'], int)

        login = self.client.post(
            '/api/users/login',
            json={'email': 'carol@example.com', 'password': 'pw-1'},
        )
        self.assertEqual(login.status_code, 200, login.text)
        payload = login.json()
        self.assertEqual(payload['user_id'], body['user_id'])
        self.assertEqual(payload['token_type'], 'bearer')
        secret = self.app.state.context.auth.auth_secret
        self.assertEqual(
            verify_access_token(payload['access_token'], secret),
            body['user_id'],
        )
        me = self.client.get(
            '/api/auth/me',
            headers=bearer(payload['access_token']),
        )
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()['user_id'], body['user_id'])
        self.assertEqual(me.json()['name'], 'Carol')
        ghost = issue_access_token('missing-user', secret, ttl_seconds=60)
        missing_user = self.client.get('/api/auth/me', headers=bearer(ghost))
        self.assertEqual(missing_user.status_code, 401, missing_user.text)
        self.assertEqual(
            missing_user.json()['error']['code'], 'UNAUTHORIZED'
        )

    def test_token_is_authoritative_over_actor_header(self) -> None:
        response = self.client.get(
            f"/api/users/{self.user_a['user_id']}/projects",
            headers={
                **self.headers_a,
                'X-Actor-Id': self.user_b['user_id'],
            },
        )
        self.assertEqual(response.status_code, 200, response.text)

    def test_missing_malformed_tampered_expired_and_forged_headers(self) -> None:
        path = f'/api/projects/{self.project_id}'
        secret = self.app.state.context.auth.auth_secret
        tampered = self.token_a[:-1] + (
            'A' if self.token_a[-1] != 'A' else 'B'
        )
        expired = issue_access_token(
            self.user_a['user_id'], secret, ttl_seconds=-1
        )
        cases = {
            'missing': {},
            'malformed': {'Authorization': 'Token abc'},
            'missing-token': {'Authorization': 'Bearer'},
            'tampered': bearer(tampered),
            'expired': bearer(expired),
            'forged-actor-header': {
                'X-Actor-Id': self.user_a['user_id']
            },
            'forged-with-bad-token': {
                'Authorization': 'Bearer not-a-token',
                'X-Actor-Id': self.user_a['user_id'],
            },
        }
        for name, headers in cases.items():
            with self.subTest(name=name):
                response = self.client.get(path, headers=headers)
                self.assertEqual(
                    response.status_code, 401, response.text
                )
                self.assertEqual(
                    response.json()['error']['code'], 'UNAUTHORIZED'
                )

    def test_non_member_is_forbidden_until_added(self) -> None:
        b = self.headers_b
        project_paths = [
            f'/api/projects/{self.project_id}',
            f'/api/projects/{self.project_id}/library/tree',
            f'/api/projects/{self.project_id}/tasks',
            f'/api/projects/{self.project_id}/agent/sessions',
            f'/api/projects/{self.project_id}/analyses',
            f'/api/projects/{self.project_id}/llm/config',
            f'/api/projects/{self.project_id}/members',
            f'/api/projects/{self.project_id}/versions',
            f'/api/projects/{self.project_id}/environments',
            f'/api/projects/{self.project_id}/tasks/{self.task_id}'
            '/executions/latest',
            f'/api/library/testpoints/{self.testpoint_id}/revisions/1',
            f'/api/results/runs/run-1',
            '/api/results/runs',
            f'/api/results/runs?task_id={self.task_id}',
            '/api/results/compare?base_run_id=run-1&target_run_id=run-1',
            f'/api/agent/sessions/{self.session.session_id}',
        ]
        for path in project_paths:
            with self.subTest(path=path):
                response = self.client.get(path, headers=b)
                if path == '/api/results/runs':
                    self.assertEqual(
                        response.status_code, 200, response.text
                    )
                    self.assertEqual(response.json(), [])
                else:
                    self.assertEqual(
                        response.status_code, 403, response.text
                    )
                    self.assertEqual(
                        response.json()['error']['code'], 'FORBIDDEN'
                    )

        own = self.client.get(
            f"/api/users/{self.user_a['user_id']}/projects", headers=b
        )
        self.assertEqual(own.status_code, 403, own.text)
        self.assertEqual(own.json()['error']['code'], 'FORBIDDEN')

        blocked = self.client.post(
            f'/api/projects/{self.project_id}/agent/sessions',
            headers=b,
            json={'prompt': '你好'},
        )
        self.assertEqual(blocked.status_code, 403, blocked.text)

        added = self.client.post(
            f'/api/projects/{self.project_id}/members',
            headers=self.headers_a,
            json={'user_id': self.user_b['user_id']},
        )
        self.assertEqual(added.status_code, 201, added.text)

        allowed_paths = [
            f'/api/projects/{self.project_id}',
            f'/api/projects/{self.project_id}/library/tree',
            f'/api/projects/{self.project_id}/tasks',
            f'/api/projects/{self.project_id}/agent/sessions',
            f'/api/projects/{self.project_id}/analyses',
            f'/api/projects/{self.project_id}/llm/config',
            f'/api/library/testpoints/{self.testpoint_id}/revisions/1',
            '/api/results/runs/run-1',
            f'/api/results/runs?task_id={self.task_id}',
        ]
        for path in allowed_paths:
            with self.subTest(allowed=path):
                response = self.client.get(path, headers=b)
                self.assertEqual(
                    response.status_code, 200, response.text
                )
        own = self.client.get(
            f"/api/users/{self.user_b['user_id']}/projects", headers=b
        )
        self.assertEqual(own.status_code, 200, own.text)
        still_forbidden = self.client.get(
            f"/api/users/{self.user_a['user_id']}/projects", headers=b
        )
        self.assertEqual(still_forbidden.status_code, 403)

    def test_agent_sse_requires_token_and_membership(self) -> None:
        path = f'/api/projects/{self.project_id}/agent/sessions'
        no_token = self.client.post(path, json={'prompt': '你好'})
        self.assertEqual(no_token.status_code, 401, no_token.text)
        self.assertEqual(
            no_token.json()['error']['code'], 'UNAUTHORIZED'
        )
        non_member = self.client.post(
            path, headers=self.headers_b, json={'prompt': '你好'}
        )
        self.assertEqual(non_member.status_code, 403, non_member.text)
        self.assertEqual(
            non_member.json()['error']['code'], 'FORBIDDEN'
        )

    def test_project_404_is_preserved_for_authenticated_users(self) -> None:
        response = self.client.get(
            '/api/projects/missing', headers=self.headers_a
        )
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(
            response.json()['error']['code'], 'PROJECT_NOT_FOUND'
        )


if __name__ == '__main__':
    unittest.main()
