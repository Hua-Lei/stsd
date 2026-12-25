'''AccessEnvironmentWriter 的凭据剥离、保留旧密文与错误折叠测试。'''

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from stsd.access import (
    CreateProject,
    GetProjectConfigRaw,
    ListProjectEnvironments,
    build_access_app,
)
from stsd.access.adapters import orm as access_orm
from stsd.agent.errors import ToolFailure
from stsd.config import get_engine, get_session_factory
from stsd.integration.agent import AccessEnvironmentWriter

ACTOR = 'actor-1'
OLD_SECRETS = (
    'old-admin-token',
    'old-password',
    'old-client-secret',
    'old-var-secret',
    'old-hook-secret',
    'old-nested-key',
)


class AccessEnvironmentWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        access_orm.start_mappers()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp.name) / 'environments.db'
        self.engine = get_engine(f'sqlite:///{db_path}')
        access_orm.metadata.create_all(self.engine)
        self.access = build_access_app(
            get_session_factory(self.engine)
        )
        self.project = self.access.create_project(
            CreateProject(
                actor_id=ACTOR,
                project_name='Demo',
                web_config={
                    'default_env_id': 'default',
                    'environments': [
                        {
                            'id': 'default',
                            'name': '已有环境',
                            'target_version': 'v1',
                            'base_url': 'http://old.example.test',
                            'variables': {
                                'API_TOKEN': 'old-var-secret',
                                'PLAIN': 'keep',
                            },
                            'hooks': {
                                'before_run': {
                                    'url': 'http://hooks.test/old',
                                    'method': 'POST',
                                    'headers': {
                                        'Authorization': (
                                            'Bearer old-hook-secret'
                                        ),
                                        'X-Trace': 'old-trace',
                                    },
                                    'timeout': 5,
                                }
                            },
                            'auth_profiles': {
                                'admin': {
                                    'kind': 'bearer',
                                    'token': 'old-admin-token',
                                },
                                'member': {
                                    'kind': 'http_login',
                                    'login_url': '/old-login',
                                    'headers': {
                                        'X-Client-Secret': (
                                            'old-client-secret'
                                        ),
                                        'X-Tenant': 'tenant-1',
                                    },
                                    'body': {
                                        'username': 'old-user',
                                        'password': 'old-password',
                                        'remember': True,
                                        'nested': {
                                            'api_key': 'old-nested-key',
                                            'plain': 'keep',
                                        },
                                    },
                                    'token_path': 'data.token',
                                },
                            },
                        }
                    ],
                },
            )
        )
        self.project_id = self.project.project_id
        self.writer = AccessEnvironmentWriter(self.access)

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def raw_environment(self, env_id: str) -> dict:
        config = self.access.get_project_config_raw(
            GetProjectConfigRaw(project_id=self.project_id)
        )
        for environment in config.web_config['environments']:
            if environment['id'] == env_id:
                return environment
        raise AssertionError(f'environment {env_id!r} not found')

    def test_create_strips_every_secret_and_reports_unconfigured_paths(
        self,
    ) -> None:
        result = self.writer.upsert_environment(
            ACTOR,
            self.project_id,
            env_id='staging',
            name='预发环境',
            target_version='v2',
            base_url='https://staging.example.test',
            allow_trial=False,
            is_default=True,
            variables={
                'API_TOKEN': 'real-var-secret',
                'PLAIN': 'plain-value',
            },
            hooks={
                'before_run': {
                    'url': 'https://hooks.test/reset',
                    'method': 'POST',
                    'headers': {
                        'Authorization': 'Bearer real-hook-secret',
                        'X-Trace': 'trace-1',
                    },
                    'timeout': 5,
                }
            },
            auth_profiles={
                'admin': {
                    'kind': 'bearer',
                    'token': 'real-admin-token',
                },
                'member': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'headers': {
                        'X-Client-Secret': 'real-client-secret',
                        'X-Tenant': 'tenant-2',
                    },
                    'body': {
                        'username': 'alice',
                        'password': '123456',
                        'nested': {'api_key': 'real-nested-key'},
                    },
                    'token_path': 'data.token',
                },
                'cookie_role': {
                    'kind': 'http_login',
                    'login_url': 'https://login.example.test/session',
                    'extract_mode': 'cookie',
                    'cookie_name': 'session',
                    'body': {'password': 'cookie-password'},
                },
            },
        )

        self.assertEqual(result['id'], 'staging')
        self.assertEqual(result['name'], '预发环境')
        self.assertEqual(result['target_version'], 'v2')
        self.assertEqual(
            result['base_url'], 'https://staging.example.test'
        )
        self.assertFalse(result['allow_trial'])
        self.assertEqual(
            result['variables']['API_TOKEN'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(result['variables']['PLAIN'], 'plain-value')
        self.assertEqual(
            result['hooks']['before_run']['headers']['Authorization'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(
            result['auth_profiles']['admin']['token'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        member = result['auth_profiles']['member']
        self.assertEqual(
            member['headers']['X-Client-Secret'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(member['headers']['X-Tenant'], 'tenant-2')
        self.assertEqual(
            member['body']['password'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(
            member['body']['nested']['api_key'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(
            result['auth_profiles']['cookie_role']['body']['password'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(
            set(result['unconfigured_secrets']),
            {
                'variables.API_TOKEN',
                'hooks.before_run.headers.Authorization',
                'auth_profiles.admin.token',
                'auth_profiles.member.headers.X-Client-Secret',
                'auth_profiles.member.body.password',
                'auth_profiles.member.body.nested.api_key',
                'auth_profiles.cookie_role.body.password',
            },
        )
        serialized = json.dumps(result, ensure_ascii=False)
        for secret in (
            'real-var-secret',
            'real-hook-secret',
            'real-admin-token',
            'real-client-secret',
            '123456',
            'real-nested-key',
            'cookie-password',
        ):
            self.assertNotIn(secret, serialized)

        raw = self.raw_environment('staging')
        self.assertEqual(raw['variables']['API_TOKEN'], '')
        self.assertEqual(raw['variables']['PLAIN'], 'plain-value')
        self.assertEqual(
            raw['hooks']['before_run']['headers']['Authorization'], ''
        )
        self.assertEqual(raw['auth_profiles']['admin']['token'], '')
        raw_member = raw['auth_profiles']['member']
        self.assertEqual(
            raw_member['headers']['X-Client-Secret'], ''
        )
        self.assertEqual(raw_member['body']['password'], '')
        self.assertEqual(
            raw_member['body']['nested']['api_key'], ''
        )
        self.assertEqual(
            raw['auth_profiles']['cookie_role']['body']['password'], ''
        )
        raw_text = json.dumps(raw, ensure_ascii=False)
        for secret in (
            'real-var-secret',
            'real-hook-secret',
            'real-admin-token',
            'real-client-secret',
            '123456',
            'real-nested-key',
            'cookie-password',
        ):
            self.assertNotIn(secret, raw_text)
        listed = self.access.list_project_environments(
            ListProjectEnvironments(project_id=self.project_id)
        )
        self.assertEqual(listed.default_env_id, 'staging')

    def test_update_preserves_existing_secrets_and_non_secret_updates(
        self,
    ) -> None:
        result = self.writer.upsert_environment(
            ACTOR,
            self.project_id,
            env_id='default',
            name='已更新环境',
            base_url='http://new.example.test',
            variables={
                'API_TOKEN': 'agent-var-secret',
                'NEW_VAR': 'new',
            },
            hooks={
                'before_run': {
                    'url': 'http://hooks.test/new',
                    'method': 'PUT',
                    'headers': {
                        'Authorization': 'Bearer agent-hook-secret',
                        'X-New': '1',
                    },
                    'timeout': 10,
                }
            },
            auth_profiles={
                'admin': {
                    'kind': 'bearer',
                    'token': 'agent-token',
                },
                'member': {
                    'kind': 'http_login',
                    'login_url': '/new-login',
                    'body': {
                        'username': 'new-user',
                        'password': '123456',
                    },
                    'token_path': 'data.token',
                },
            },
        )

        raw = self.raw_environment('default')
        self.assertEqual(raw['name'], '已更新环境')
        self.assertEqual(raw['base_url'], 'http://new.example.test')
        self.assertEqual(raw['target_version'], 'v1')
        self.assertEqual(raw['variables']['API_TOKEN'], 'old-var-secret')
        self.assertEqual(raw['variables']['NEW_VAR'], 'new')
        hook = raw['hooks']['before_run']
        self.assertEqual(hook['url'], 'http://hooks.test/new')
        self.assertEqual(hook['method'], 'PUT')
        self.assertEqual(hook['timeout'], 10.0)
        self.assertEqual(
            hook['headers']['Authorization'], 'Bearer old-hook-secret'
        )
        self.assertEqual(hook['headers']['X-New'], '1')
        admin = raw['auth_profiles']['admin']
        self.assertEqual(admin['token'], 'old-admin-token')
        member = raw['auth_profiles']['member']
        self.assertEqual(member['login_url'], '/new-login')
        self.assertEqual(member['body']['username'], 'new-user')
        self.assertEqual(member['body']['password'], 'old-password')
        self.assertEqual(member['body']['nested']['api_key'], 'old-nested-key')
        self.assertEqual(
            member['headers']['X-Client-Secret'], 'old-client-secret'
        )
        self.assertEqual(member['headers']['X-Tenant'], 'tenant-1')

        result_text = json.dumps(result, ensure_ascii=False)
        for secret in OLD_SECRETS + ('agent-token', '123456'):
            self.assertNotIn(secret, result_text)
        self.assertEqual(result['unconfigured_secrets'], [])
        self.assertEqual(
            result['auth_profiles']['admin']['token']['is_set'], True
        )
        self.assertEqual(
            result['auth_profiles']['member']['body']['password']['is_set'],
            True,
        )

    def test_update_without_auth_profiles_keeps_old_configuration(self) -> None:
        self.writer.upsert_environment(
            ACTOR,
            self.project_id,
            env_id='default',
            name='只改名称',
        )
        raw = self.raw_environment('default')
        self.assertEqual(raw['name'], '只改名称')
        self.assertEqual(
            raw['auth_profiles']['admin']['token'], 'old-admin-token'
        )
        self.assertEqual(
            raw['auth_profiles']['member']['body']['password'],
            'old-password',
        )
        self.assertEqual(raw['variables']['API_TOKEN'], 'old-var-secret')

    def test_access_errors_are_folded_into_tool_failures(self) -> None:
        with self.assertRaises(ToolFailure) as raised:
            self.writer.upsert_environment(
                ACTOR,
                'missing-project',
                env_id='staging',
                name='预发',
            )
        self.assertEqual(raised.exception.code, 'PROJECT_NOT_FOUND')

        with self.assertRaises(ToolFailure) as raised:
            self.writer.upsert_environment(
                ACTOR,
                self.project_id,
                env_id='bad env id',
                name='非法 id',
            )
        self.assertEqual(raised.exception.code, 'INVALID_ARGUMENT')

    def test_register_headers_and_body_secrets_are_sanitized_and_reported(
        self,
    ) -> None:
        result = self.writer.upsert_environment(
            ACTOR,
            self.project_id,
            env_id='reg-env',
            name='自动注册环境',
            base_url='http://example.test',
            auth_profiles={
                'member': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'token_path': 'token',
                    'body': {'username': 'u', 'password': 'secret-login-pw'},
                    'register_url': '/auth/register',
                    'register_headers': {
                        'X-Register-Secret': 'secret-reg-hdr',
                        'X-Trace': 'ok',
                    },
                    'register_body': {
                        'username': 'u',
                        'password': 'secret-reg-pw',
                    },
                }
            },
        )
        raw = self.raw_environment('reg-env')
        raw_text = json.dumps(raw, ensure_ascii=False)
        for secret in ('secret-login-pw', 'secret-reg-hdr', 'secret-reg-pw'):
            self.assertNotIn(secret, raw_text)
        self.assertIn(
            'auth_profiles.member.register_headers.X-Register-Secret',
            result['unconfigured_secrets'],
        )
        self.assertIn(
            'auth_profiles.member.register_body.password',
            result['unconfigured_secrets'],
        )


if __name__ == '__main__':
    unittest.main()
