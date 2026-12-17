'''项目环境配置 API 的校验、脱敏与快照测试。'''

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


def _environment_payload(**extra: object) -> dict:
    payload: dict[str, object] = {
        'id': 'dev',
        'name': '开发环境',
        'base_url': 'http://example.test',
        'target_version': 'v1',
        'variables': {
            'API_KEY': 'secret',
            'PLAIN': 'plain',
        },
        'hooks': {
            'before_run': {
                'url': 'http://hooks.test/reset',
                'method': 'post',
                'headers': {
                    'Authorization': 'Bearer token',
                    'X-Trace': 'trace',
                },
                'timeout': 5,
            }
        },
        'allow_trial': True,
    }
    payload.update(extra)
    return payload


class EnvironmentApiTest(unittest.TestCase):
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
        self.engine = get_engine(f'sqlite:///{base / "env.db"}')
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
        project = self.client.post(
            '/api/projects',
            headers=self.headers,
            json={
                'name': 'Demo',
                'web_config': {
                    'environments': [],
                    'default_env_id': '',
                },
            },
        )
        self.assertEqual(project.status_code, 201, project.text)
        self.project_id = project.json()['project_id']
        self.env_path = f'/api/projects/{self.project_id}/environments'

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    def _add_environment(self, payload: dict) -> dict:
        response = self.client.post(
            self.env_path, headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_environment_crud_masks_secrets_and_preserves_them_on_update(self) -> None:
        created = self._add_environment(
            _environment_payload(is_default=True)
        )
        self.assertEqual(created['id'], 'dev')
        self.assertEqual(
            created['variables']['API_KEY'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertEqual(created['variables']['PLAIN'], 'plain')
        self.assertEqual(
            created['hooks']['before_run'],
            {
                'url': 'http://hooks.test/reset',
                'method': 'POST',
                'headers': {
                    'Authorization': {
                        'value': None,
                        'is_set': True,
                        'hint': '****oken',
                    },
                    'X-Trace': 'trace',
                },
                'timeout': 5.0,
            },
        )
        project_view = self.client.get(
            f'/api/projects/{self.project_id}', headers=self.headers
        )
        self.assertEqual(project_view.status_code, 200, project_view.text)
        self.assertEqual(
            project_view.json()['web_config']['environments'][0]['variables'][
                'API_KEY'
            ],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )

        listed = self.client.get(self.env_path, headers=self.headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        body = listed.json()
        self.assertEqual(body['default_env_id'], 'dev')
        self.assertEqual(
            body['environments'][0]['variables']['API_KEY']['value'], None
        )

        second = self._add_environment(
            _environment_payload(id='prod', name='生产环境')
        )
        self.assertEqual(second['id'], 'prod')
        listed = self.client.get(self.env_path, headers=self.headers).json()
        self.assertEqual(listed['default_env_id'], 'dev')
        self.assertEqual(
            [env['id'] for env in listed['environments']], ['dev', 'prod']
        )

        updated = self.client.put(
            f'{self.env_path}/dev',
            headers=self.headers,
            json={'base_url': 'http://new.example.test'},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(
            updated.json()['base_url'], 'http://new.example.test'
        )
        self.assertEqual(
            updated.json()['variables']['API_KEY'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertEqual(
            updated.json()['hooks']['before_run']['headers']['Authorization'],
            {'value': None, 'is_set': True, 'hint': '****oken'},
        )

        replaced = self.client.put(
            f'{self.env_path}/dev',
            headers=self.headers,
            json={
                'variables': {
                    'API_KEY': None,
                    'PLAIN': 'changed',
                },
                'hooks': {
                    'before_run': {
                        'url': 'http://hooks.test/reset-2',
                        'headers': {
                            'Authorization': {
                                'value': None,
                                'is_set': True,
                            },
                            'X-New': 'added',
                        },
                    }
                },
                'allow_trial': False,
            },
        )
        self.assertEqual(replaced.status_code, 200, replaced.text)
        payload = replaced.json()
        self.assertEqual(
            payload['variables']['API_KEY'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertEqual(payload['variables']['PLAIN'], 'changed')
        self.assertEqual(
            payload['hooks']['before_run']['headers']['Authorization'],
            {'value': None, 'is_set': True, 'hint': '****oken'},
        )
        self.assertEqual(
            payload['hooks']['before_run']['headers']['X-New'], 'added'
        )
        self.assertEqual(payload['hooks']['before_run']['method'], 'POST')
        self.assertFalse(payload['allow_trial'])

        removed = self.client.delete(
            f'{self.env_path}/dev', headers=self.headers
        )
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(removed.json()['default_env_id'], 'prod')
        self.assertEqual(
            [env['id'] for env in removed.json()['environments']], ['prod']
        )

        changed_default = self.client.put(
            f'{self.env_path}/prod',
            headers=self.headers,
            json={'is_default': True},
        )
        self.assertEqual(changed_default.status_code, 200, changed_default.text)

    def test_invalid_hooks_fail_before_persisting(self) -> None:
        invalid_cases = {
            'method': {
                'hooks': {
                    'before_run': {
                        'url': 'http://hooks.test/reset',
                        'method': 'PATCH',
                    }
                }
            },
            'timeout': {
                'hooks': {
                    'before_run': {
                        'url': 'http://hooks.test/reset',
                        'timeout': -1,
                    }
                }
            },
            'url': {
                'hooks': {
                    'before_run': {'url': 'not-a-url'}
                }
            },
        }
        for name, override in invalid_cases.items():
            with self.subTest(name=name):
                response = self.client.post(
                    self.env_path,
                    headers=self.headers,
                    json=_environment_payload(
                        id=f'invalid-{name}', **override
                    ),
                )
                self.assertIn(response.status_code, (400, 422), response.text)
                self.assertEqual(
                    response.json()['error']['code'], 'INVALID_ARGUMENT'
                )

        listed = self.client.get(self.env_path, headers=self.headers).json()
        self.assertEqual(listed['environments'], [])

        created = self._add_environment(_environment_payload())
        before = self.client.get(self.env_path, headers=self.headers).json()
        for name, override in invalid_cases.items():
            with self.subTest(update=name):
                response = self.client.put(
                    f'{self.env_path}/dev',
                    headers=self.headers,
                    json=override,
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(
                    response.json()['error']['code'], 'INVALID_ARGUMENT'
                )
        after = self.client.get(self.env_path, headers=self.headers).json()
        self.assertEqual(after, before)
        self.assertEqual(created['id'], 'dev')

    def test_project_creation_rejects_invalid_hook(self) -> None:
        response = self.client.post(
            '/api/projects',
            headers=self.headers,
            json={
                'name': 'Invalid',
                'web_config': {
                    'default_env_id': 'dev',
                    'environments': [
                        {
                            'id': 'dev',
                            'hooks': {
                                'before_run': {
                                    'url': 'http://hooks.test/reset',
                                    'timeout': 0,
                                }
                            },
                        }
                    ],
                },
            },
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(
            response.json()['error']['code'], 'INVALID_ARGUMENT'
        )

    def test_auth_profiles_are_masked_and_preserved_on_update(self) -> None:
        created = self._add_environment(
            _environment_payload(
                is_default=True,
                auth_profiles={
                    'admin': {
                        'kind': 'bearer',
                        'token': 'admin-secret',
                    },
                    'member': {
                        'kind': 'http_login',
                        'login_url': '/auth/login',
                        'headers': {'X-Client-Secret': 'client-secret'},
                        'body': {
                            'username': 'member',
                            'password': 'member-password',
                        },
                        'token_path': 'data.token',
                    },
                },
            )
        )
        admin = created['auth_profiles']['admin']
        self.assertEqual(
            admin['token'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertNotIn('admin-secret', str(created))
        member = created['auth_profiles']['member']
        self.assertEqual(
            member['body']['password'],
            {'value': None, 'is_set': True, 'hint': '****word'},
        )
        self.assertEqual(
            member['headers']['X-Client-Secret'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertNotIn('member-password', str(created))

        project_view = self.client.get(
            f'/api/projects/{self.project_id}', headers=self.headers
        ).json()
        self.assertEqual(
            project_view['web_config']['environments'][0]['auth_profiles'][
                'member'
            ]['body']['password'],
            {'value': None, 'is_set': True, 'hint': '****word'},
        )

        omitted = self.client.put(
            f'{self.env_path}/dev',
            headers=self.headers,
            json={'base_url': 'http://changed.example.test'},
        )
        self.assertEqual(omitted.status_code, 200, omitted.text)
        self.assertEqual(
            omitted.json()['auth_profiles']['admin']['token'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertEqual(
            omitted.json()['auth_profiles']['member']['body']['password'],
            {'value': None, 'is_set': True, 'hint': '****word'},
        )

        masked_update = self.client.put(
            f'{self.env_path}/dev',
            headers=self.headers,
            json={
                'auth_profiles': {
                    'admin': {
                        'kind': 'bearer',
                        'token': None,
                    },
                    'member': {
                        'kind': 'http_login',
                        'login_url': '/auth/login',
                        'headers': {'X-Client-Secret': None},
                        'body': {
                            'username': 'member',
                            'password': None,
                        },
                        'token_path': 'data.token',
                    },
                }
            },
        )
        self.assertEqual(masked_update.status_code, 200, masked_update.text)
        masks = masked_update.json()['auth_profiles']
        self.assertEqual(
            masks['admin']['token'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertEqual(
            masks['member']['body']['password'],
            {'value': None, 'is_set': True, 'hint': '****word'},
        )
        self.assertEqual(
            masks['member']['headers']['X-Client-Secret'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )

        invalid_role = self.client.put(
            f'{self.env_path}/dev',
            headers=self.headers,
            json={
                'auth_profiles': {
                    'Admin': {'kind': 'bearer', 'token': 'x'}
                }
            },
        )
        self.assertEqual(invalid_role.status_code, 422, invalid_role.text)
        self.assertEqual(
            invalid_role.json()['error']['code'], 'INVALID_ARGUMENT'
        )

    def test_task_snapshot_is_masked(self) -> None:
        self._add_environment(
            _environment_payload(
                is_default=True,
                auth_profiles={
                    'admin': {
                        'kind': 'bearer',
                        'token': 'task-secret',
                    }
                },
            )
        )
        version = self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={
                'proj_ver': 'v1.0',
                'docs': [{'kind': 'requirements', 'text': '需求'}],
            },
        )
        self.assertEqual(version.status_code, 201, version.text)
        section = self.client.post(
            f'/api/projects/{self.project_id}/library/sections',
            headers=self.headers,
            json={'name': '模块', 'parent_id': None},
        )
        self.assertEqual(section.status_code, 201, section.text)
        testpoint = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': section.json()['node_id'],
                'name': '用例',
                'proj_ver': 'v1.0',
            },
        )
        self.assertEqual(testpoint.status_code, 201, testpoint.text)
        testpoint_id = testpoint.json()['node_id']
        main_file = 'tests/test_env.py'
        files = {main_file: 'def test_ok():\n    assert True\n'}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version=f'{sys.version_info.major}.{sys.version_info.minor}',
            main_file=main_file,
            inputs=('base_url',),
        )
        saved = self.client.put(
            f'/api/library/testpoints/{testpoint_id}'
            '/revisions/1/implementation',
            headers=self.headers,
            json={'implementation': implementation.to_dict(), 'files': files},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        frozen = self.client.post(
            f'/api/library/testpoints/{testpoint_id}'
            '/revisions/1/freeze',
            headers=self.headers,
        )
        self.assertEqual(frozen.status_code, 200, frozen.text)
        task = self.client.post(
            f'/api/projects/{self.project_id}/tasks',
            headers=self.headers,
            json={'project_version': 'v1.0', 'title': '回归'},
        )
        self.assertEqual(task.status_code, 201, task.text)
        task_id = task.json()['task_id']
        added = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/items',
            headers=self.headers,
            json={'testpoint_ids': [testpoint_id]},
        )
        self.assertEqual(added.status_code, 200, added.text)
        locked = self.client.post(
            f'/api/projects/{self.project_id}/tasks/{task_id}/lock',
            headers=self.headers,
        )
        self.assertEqual(locked.status_code, 200, locked.text)

        detail = self.client.get(
            f'/api/projects/{self.project_id}/tasks/{task_id}',
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        snapshot = detail.json()['config_snapshot']
        self.assertEqual(snapshot['id'], 'dev')
        self.assertEqual(
            snapshot['variables']['API_KEY'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertEqual(snapshot['variables']['PLAIN'], 'plain')
        self.assertEqual(
            snapshot['hooks']['before_run']['headers']['Authorization'],
            {'value': None, 'is_set': True, 'hint': '****oken'},
        )
        self.assertEqual(
            snapshot['hooks']['before_run']['headers']['X-Trace'], 'trace'
        )
        self.assertEqual(
            snapshot['auth_profiles']['admin']['token'],
            {'value': None, 'is_set': True, 'hint': '****cret'},
        )
        self.assertNotIn('task-secret', str(snapshot))


if __name__ == '__main__':
    unittest.main()
