'''项目环境配置值对象专项测试。'''

from __future__ import annotations

import json
import unittest

from stsd.shared.env_config import (
    REDACTED,
    AuthProfileConfig,
    EnvironmentConfig,
    HookConfig,
    InvalidEnvironmentConfig,
    ProjectEnvironments,
    masked_value,
)


def _hook_dict(url: str = 'http://hooks.test/reset', **extra: object) -> dict:
    return {'url': url, **extra}


class HookConfigTest(unittest.TestCase):
    def test_rejects_invalid_url(self) -> None:
        for url in ('', '   ', 'not-a-url', 'ftp://hooks.test/x', 'http://'):
            with self.subTest(url=url), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                HookConfig(url=url)

    def test_rejects_invalid_method(self) -> None:
        for method in ('PATCH', '', None, 1):
            with self.subTest(method=method), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                HookConfig(
                    url='http://hooks.test/reset',
                    method=method,  # type: ignore[arg-type]
                )

    def test_normalizes_method_and_trims_url(self) -> None:
        hook = HookConfig(
            url='  https://hooks.test/reset  ', method='post'
        )
        self.assertEqual(hook.url, 'https://hooks.test/reset')
        self.assertEqual(hook.method, 'POST')

    def test_rejects_non_positive_or_invalid_timeout(self) -> None:
        for timeout in (0, 0.0, -1, True, '1', float('nan'), float('inf')):
            with self.subTest(timeout=timeout), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                HookConfig(
                    url='http://hooks.test/reset',
                    timeout=timeout,  # type: ignore[arg-type]
                )

    def test_caps_timeout_at_120_seconds(self) -> None:
        hook = HookConfig(url='http://hooks.test/reset', timeout=999)
        self.assertEqual(hook.timeout, 120.0)
        self.assertEqual(
            HookConfig(url='http://hooks.test/reset', timeout=3).timeout,
            3.0,
        )

    def test_from_dict_and_to_dict_roundtrip(self) -> None:
        hook = HookConfig.from_dict(
            _hook_dict(headers={'X-Test': 'v'}, timeout=5)
        )
        self.assertEqual(
            hook.to_dict(),
            {
                'url': 'http://hooks.test/reset',
                'method': 'POST',
                'headers': {'X-Test': 'v'},
                'timeout': 5.0,
            },
        )
        self.assertEqual(HookConfig.from_dict(_hook_dict()).method, 'POST')

    def test_masked_dict_masks_sensitive_headers_only(self) -> None:
        hook = HookConfig(
            url='http://hooks.test/reset',
            headers={
                'Authorization': 'Bearer secret',
                'X-API-Key': 'abc',
                'X-Trace': 'trace',
            },
        )
        masked = hook.masked_dict()
        self.assertEqual(masked['headers']['Authorization'], masked_value('Bearer secret'))
        self.assertEqual(masked['headers']['X-API-Key'], masked_value('abc'))
        self.assertEqual(masked['headers']['X-Trace'], 'trace')
        self.assertEqual(hook.to_dict()['headers']['Authorization'], 'Bearer secret')


class EnvironmentConfigTest(unittest.TestCase):
    def _environment(self) -> EnvironmentConfig:
        return EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'name': '开发环境',
                'base_url': 'http://example.test',
                'target_version': 'v1',
                'variables': {
                    'API_KEY': 'secret-key',
                    'PLAIN': 'plain-value',
                },
                'hooks': {
                    'before_run': _hook_dict(
                        headers={
                            'Authorization': 'Bearer hook-secret',
                            'X-Trace': 'trace',
                        }
                    ),
                    'after_run': _hook_dict('http://hooks.test/cleanup'),
                },
                'allow_trial': False,
            }
        )

    def test_masked_dict_masks_sensitive_variables_and_hook_headers(self) -> None:
        env = self._environment()
        masked = env.masked_dict()
        self.assertEqual(masked['variables']['API_KEY'], masked_value('secret-key'))
        self.assertEqual(masked['variables']['PLAIN'], 'plain-value')
        self.assertEqual(
            masked['hooks']['before_run']['headers']['Authorization'],
            masked_value('Bearer hook-secret'),
        )
        self.assertEqual(
            masked['hooks']['before_run']['headers']['X-Trace'], 'trace'
        )
        self.assertEqual(
            masked['hooks']['after_run']['headers'], {}
        )
        self.assertEqual(env.to_dict()['variables']['API_KEY'], 'secret-key')
        self.assertEqual(
            env.to_dict()['hooks']['before_run']['headers']['Authorization'],
            'Bearer hook-secret',
        )

    def test_merge_secrets_preserves_old_plaintext_and_overwrites_new_values(self) -> None:
        old = self._environment()
        incoming = EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'name': '新名称',
                'base_url': 'http://example.test',
                'variables': {
                    'API_KEY': None,
                    'PLAIN': '***REDACTED***',
                    'ADDED': {'value': None, 'is_set': True, 'hint': '****'},
                    'NEW': 'new-value',
                    'MISSING': None,
                },
                'hooks': {
                    'before_run': _hook_dict(
                        headers={
                            'Authorization': {'value': None, 'is_set': True},
                            'X-Trace': 'new-trace',
                        }
                    ),
                    'after_run': _hook_dict('http://hooks.test/new-cleanup'),
                },
            }
        )
        merged = incoming.merge_secrets(old)
        self.assertEqual(merged.name, '新名称')
        self.assertEqual(merged.variables['API_KEY'], 'secret-key')
        self.assertEqual(merged.variables['PLAIN'], 'plain-value')
        self.assertNotIn('ADDED', merged.variables)
        self.assertEqual(merged.variables['NEW'], 'new-value')
        self.assertNotIn('MISSING', merged.variables)
        before = merged.hooks.before_run
        assert before is not None
        self.assertEqual(before.headers['Authorization'], 'Bearer hook-secret')
        self.assertEqual(before.headers['X-Trace'], 'new-trace')
        after = merged.hooks.after_run
        assert after is not None
        self.assertEqual(after.url, 'http://hooks.test/new-cleanup')

    def test_merge_secrets_without_old_drops_masked_placeholders(self) -> None:
        incoming = EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'variables': {'API_KEY': None, 'PLAIN': 'value'},
                'hooks': {
                    'before_run': _hook_dict(
                        headers={'Authorization': REDACTED, 'X-Trace': 't'}
                    )
                },
            }
        )
        merged = incoming.merge_secrets(None)
        self.assertEqual(merged.variables, {'PLAIN': 'value'})
        before = merged.hooks.before_run
        assert before is not None
        self.assertEqual(before.headers, {'X-Trace': 't'})

    def test_resolve_bindings_uses_base_url_and_variables(self) -> None:
        env = EnvironmentConfig(
            id='dev',
            base_url='http://example.test',
            variables={'TOKEN': 'token-value'},
        )
        self.assertEqual(
            env.resolve_bindings(('base_url', 'TOKEN')),
            {
                'base_url': 'http://example.test',
                'TOKEN': 'token-value',
            },
        )
        with self.assertRaises(InvalidEnvironmentConfig) as raised:
            env.resolve_bindings(('MISSING',))
        self.assertIn('MISSING', str(raised.exception))

    def test_resolve_bindings_rejects_blank_values(self) -> None:
        env = EnvironmentConfig(
            id='dev', base_url='   ', variables={'TOKEN': '  '}
        )
        for name in ('base_url', 'TOKEN'):
            with self.subTest(name=name), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                env.resolve_bindings((name,))

    def test_from_dict_rejects_invalid_variable_values(self) -> None:
        with self.assertRaises(InvalidEnvironmentConfig):
            EnvironmentConfig.from_dict(
                {'id': 'dev', 'variables': {'API_KEY': 123}}
            )

    def test_to_dict_is_json_serializable(self) -> None:
        env = self._environment()
        self.assertEqual(
            json.loads(json.dumps(env.to_dict()))['id'], 'dev'
        )


class ProjectEnvironmentsTest(unittest.TestCase):
    def _env(self, env_id: str, *, base_url: str = 'http://example.test') -> EnvironmentConfig:
        return EnvironmentConfig(
            id=env_id,
            base_url=base_url,
            variables={'API_KEY': f'{env_id}-key'},
        )

    def test_invariants_converge_default_and_reject_duplicates(self) -> None:
        dev = self._env('dev')
        prod = self._env('prod')
        envs = ProjectEnvironments(
            environments=(dev, prod), default_env_id='missing'
        )
        self.assertEqual(envs.default_env_id, 'dev')
        empty = ProjectEnvironments(default_env_id='missing')
        self.assertEqual(empty.default_env_id, '')
        with self.assertRaises(InvalidEnvironmentConfig):
            ProjectEnvironments(environments=(dev, dev))
        with self.assertRaises(InvalidEnvironmentConfig):
            ProjectEnvironments.from_dict(
                {
                    'environments': [
                        {'id': 'dup'},
                        {'id': 'dup'},
                    ]
                }
            )

    def test_add_update_remove_and_default_fallback(self) -> None:
        dev = self._env('dev')
        prod = self._env('prod')
        envs = ProjectEnvironments(environments=(dev, prod), default_env_id='prod')
        self.assertEqual(envs.default().id, 'prod')  # type: ignore[union-attr]
        self.assertEqual(envs.resolve().id, 'prod')  # type: ignore[union-attr]
        self.assertEqual(envs.resolve('dev').id, 'dev')  # type: ignore[union-attr]
        self.assertIsNone(envs.resolve('missing'))

        added = envs.add(self._env('staging'), set_default=True)
        self.assertEqual(added.default_env_id, 'staging')
        self.assertEqual(len(added.environments), 3)
        with self.assertRaises(InvalidEnvironmentConfig):
            envs.add(dev)

        incoming = EnvironmentConfig.from_dict(
            {'id': 'dev', 'variables': {'API_KEY': None, 'NEW': 'v'}}
        )
        updated = envs.update('dev', incoming)
        dev_updated = updated.get('dev')
        assert dev_updated is not None
        self.assertEqual(dev_updated.variables['API_KEY'], 'dev-key')
        self.assertEqual(dev_updated.variables['NEW'], 'v')
        self.assertEqual(updated.default_env_id, 'prod')
        with self.assertRaises(InvalidEnvironmentConfig):
            envs.update('missing', incoming)

        removed_default = envs.remove('prod')
        self.assertEqual(removed_default.default_env_id, 'dev')
        self.assertEqual(
            [env.id for env in removed_default.environments], ['dev']
        )
        removed_non_default = envs.remove('dev')
        self.assertEqual(removed_non_default.default_env_id, 'prod')
        with self.assertRaises(InvalidEnvironmentConfig):
            envs.remove('missing')

    def test_merge_secrets_merges_matching_environments(self) -> None:
        old = ProjectEnvironments(
            environments=(self._env('dev'), self._env('prod')),
            default_env_id='dev',
        )
        incoming = ProjectEnvironments.from_dict(
            {
                'default_env_id': 'dev',
                'environments': [
                    {
                        'id': 'dev',
                        'variables': {
                            'API_KEY': None,
                            'PLAIN': 'value',
                        },
                    }
                ],
            }
        )
        merged = incoming.merge_secrets(old)
        dev = merged.get('dev')
        assert dev is not None
        self.assertEqual(dev.variables['API_KEY'], 'dev-key')
        self.assertEqual(dev.variables['PLAIN'], 'value')
        self.assertIsNone(merged.get('prod'))

    def test_lenient_from_dict_tolerates_legacy_dirty_data(self) -> None:
        parsed = ProjectEnvironments.from_dict(
            {
                'default_env_id': 'dev',
                'environments': [
                    {'id': 'dev', 'base_url': 'http://example.test'},
                    {'id': 'bad', 'hooks': {'before_run': {'url': 'not-url'}}},
                    'not-a-mapping',
                ],
            },
            strict=False,
        )
        self.assertEqual([env.id for env in parsed.environments], ['dev'])
        self.assertEqual(parsed.default_env_id, 'dev')
        self.assertEqual(ProjectEnvironments.from_dict({}).environments, ())
        self.assertEqual(
            ProjectEnvironments.from_dict(None, strict=False).environments, ()
        )
        with self.assertRaises(InvalidEnvironmentConfig):
            ProjectEnvironments.from_dict(None)


if __name__ == '__main__':
    unittest.main()


class AuthProfileConfigTest(unittest.TestCase):
    def test_defaults_follow_kind(self) -> None:
        bearer = AuthProfileConfig.from_dict(
            {'kind': 'bearer', 'token': 'bearer-token'}
        )
        self.assertEqual(bearer.header_name, 'Authorization')
        self.assertEqual(bearer.header_prefix, 'Bearer ')
        api_key = AuthProfileConfig.from_dict(
            {'kind': 'api_key', 'token': 'api-key-token'}
        )
        self.assertEqual(api_key.header_name, 'X-API-Key')
        self.assertEqual(api_key.header_prefix, '')
        login = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': '/auth/login',
                'token_path': 'data.access_token',
            }
        )
        self.assertEqual(login.header_name, 'Authorization')
        self.assertEqual(login.header_prefix, 'Bearer ')
        self.assertEqual(login.method, 'POST')
        self.assertEqual(login.extract_mode, 'json')
        cookie_login = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': 'https://example.test/login',
                'extract_mode': 'cookie',
                'cookie_name': 'session',
                'method': 'get',
            }
        )
        self.assertEqual(cookie_login.header_name, 'Cookie')
        self.assertEqual(cookie_login.header_prefix, '')
        self.assertEqual(cookie_login.method, 'GET')
        self.assertEqual(cookie_login.timeout_seconds, 15.0)

    def test_caps_timeout_at_60_seconds(self) -> None:
        profile = AuthProfileConfig(
            kind='bearer', token='token-1', timeout_seconds=999
        )
        self.assertEqual(profile.timeout_seconds, 60.0)

    def test_rejects_invalid_profiles(self) -> None:
        invalid = [
            {'kind': 'unknown'},
            {'kind': 'bearer', 'token': '   '},
            {'kind': 'http_login', 'token_path': 'data.token'},
            {
                'kind': 'http_login',
                'login_url': 'login',
                'token_path': 'data.token',
            },
            {
                'kind': 'http_login',
                'login_url': 'ftp://example.test/login',
                'token_path': 'data.token',
            },
            {
                'kind': 'http_login',
                'login_url': '/login',
                'method': 'PATCH',
                'token_path': 'data.token',
            },
            {
                'kind': 'http_login',
                'login_url': '/login',
                'extract_mode': 'json',
            },
            {
                'kind': 'http_login',
                'login_url': '/login',
                'token_path': 'a..b',
            },
            {
                'kind': 'http_login',
                'login_url': '/login',
                'extract_mode': 'cookie',
            },
            {
                'kind': 'http_login',
                'login_url': '/login',
                'extract_mode': 'cookie',
                'cookie_name': 'bad cookie',
            },
            {
                'kind': 'bearer',
                'token': 'token-1',
                'timeout_seconds': 0,
            },
            {
                'kind': 'bearer',
                'token': 'token-1',
                'timeout_seconds': -1,
            },
            {
                'kind': 'bearer',
                'token': 'token-1',
                'timeout_seconds': True,
            },
            {
                'kind': 'bearer',
                'token': 'token-1',
                'headers': {'X-Api-Key': 1},
            },
            {
                'kind': 'bearer',
                'token': 'token-1',
                'body': ['not-a-mapping'],
            },
        ]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                AuthProfileConfig.from_dict(raw)

    def test_masked_dict_masks_token_headers_and_body(self) -> None:
        profile = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': '/login',
                'headers': {
                    'X-Client-Secret': 'client-secret',
                    'X-Trace': 'trace',
                },
                'body': {
                    'username': 'alice',
                    'password': 'login-password',
                    'nested': {
                        'api_key': 'nested-key',
                        'token': 'nested-token',
                        'plain': 'keep',
                    },
                },
                'token_path': 'data.token',
            }
        )
        self.assertEqual(
            profile.masked_dict()['token'],
            masked_value(''),
        )
        masked = profile.masked_dict()
        self.assertEqual(
            masked['headers']['X-Client-Secret'],
            masked_value('client-secret'),
        )
        self.assertEqual(masked['headers']['X-Trace'], 'trace')
        self.assertEqual(
            masked['body']['password'], masked_value('login-password')
        )
        self.assertEqual(masked['body']['username'], 'alice')
        self.assertEqual(
            masked['body']['nested']['api_key'],
            masked_value('nested-key'),
        )
        self.assertEqual(
            masked['body']['nested']['token'],
            masked_value('nested-token'),
        )
        self.assertEqual(masked['body']['nested']['plain'], 'keep')
        self.assertEqual(
            profile.to_dict()['body']['password'], 'login-password'
        )
        bearer = AuthProfileConfig.from_dict(
            {'kind': 'bearer', 'token': 'bearer-token'}
        )
        self.assertEqual(
            bearer.masked_dict()['token'], masked_value('bearer-token')
        )

    def test_merge_secrets_preserves_old_token_headers_and_body(self) -> None:
        old = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': '/login',
                'headers': {
                    'X-Client-Secret': 'old-secret',
                    'X-Trace': 'old-trace',
                },
                'body': {
                    'username': 'alice',
                    'password': 'old-password',
                    'nested': {
                        'api_key': 'old-api-key',
                        'plain': 'old-plain',
                    },
                },
                'token_path': 'data.token',
            }
        )
        incoming = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': '/login',
                'headers': {
                    'X-Client-Secret': None,
                    'X-Trace': 'new-trace',
                },
                'body': {
                    'username': 'alice',
                    'password': '***REDACTED***',
                    'nested': {
                        'api_key': {
                            'value': None,
                            'is_set': True,
                            'hint': '****key',
                        },
                        'plain': 'new-plain',
                    },
                },
                'token_path': 'data.token',
            }
        )
        merged = incoming.merge_secrets(old)
        self.assertEqual(merged.headers['X-Client-Secret'], 'old-secret')
        self.assertEqual(merged.headers['X-Trace'], 'new-trace')
        body = merged.to_dict()['body']
        self.assertEqual(body['password'], 'old-password')
        self.assertEqual(body['nested']['api_key'], 'old-api-key')
        self.assertEqual(body['nested']['plain'], 'new-plain')
        self.assertEqual(body['username'], 'alice')

        old_bearer = AuthProfileConfig.from_dict(
            {'kind': 'bearer', 'token': 'old-token'}
        )
        for marker in (None, '***REDACTED***', {'value': None, 'is_set': True}):
            incoming_bearer = AuthProfileConfig.from_dict(
                {'kind': 'bearer', 'token': marker}
            )
            merged_bearer = incoming_bearer.merge_secrets(old_bearer)
            self.assertEqual(merged_bearer.token, 'old-token')
        new_bearer = AuthProfileConfig.from_dict(
            {'kind': 'bearer', 'token': 'new-token'}
        )
        self.assertEqual(
            new_bearer.merge_secrets(old_bearer).token, 'new-token'
        )
        self.assertEqual(
            AuthProfileConfig.from_dict(
                {'kind': 'bearer', 'token': None}
            )
            .merge_secrets(None)
            .token,
            '',
        )
        empty_bearer = AuthProfileConfig.from_dict(
            {'kind': 'bearer', 'token': ''}
        )
        self.assertEqual(
            AuthProfileConfig.from_dict(
                {'kind': 'bearer', 'token': None}
            )
            .merge_secrets(empty_bearer)
            .token,
            '',
        )

    def test_empty_token_skeleton_is_serializable_and_runtime_still_rejects(
        self,
    ) -> None:
        from stsd.executor.adapters.auth import HttpAuthResolver
        from stsd.executor.errors import AuthResolveFailed

        for kind in ('bearer', 'api_key'):
            with self.subTest(kind=kind):
                for raw in ({'kind': kind}, {'kind': kind, 'token': ''}):
                    profile = AuthProfileConfig.from_dict(raw)
                    self.assertEqual(profile.token, '')
                    env = EnvironmentConfig(
                        id='dev', auth_profiles={'admin': profile}
                    )
                    serialized = env.to_dict()
                    self.assertEqual(
                        serialized['auth_profiles']['admin']['token'], ''
                    )
                    json.dumps(serialized, ensure_ascii=False)
                    masked = env.masked_dict()['auth_profiles']['admin']
                    self.assertEqual(
                        masked['token'],
                        {'value': None, 'is_set': False, 'hint': ''},
                    )
                    with self.assertRaises(AuthResolveFailed) as raised:
                        HttpAuthResolver().resolve(env, run_id='run-1')
                    self.assertEqual(raised.exception.role, 'admin')
                    self.assertIn(
                        'token is not configured',
                        raised.exception.reason,
                    )

    def test_environment_auth_profiles_validation_and_serialization(self) -> None:
        profile = AuthProfileConfig.from_dict(
            {'kind': 'bearer', 'token': 'admin-token'}
        )
        env = EnvironmentConfig(
            id='dev',
            auth_profiles={'admin': profile},
        )
        self.assertEqual(env.to_dict()['auth_profiles']['admin']['token'], 'admin-token')
        masked = env.masked_dict()
        self.assertEqual(
            masked['auth_profiles']['admin']['token'],
            masked_value('admin-token'),
        )
        for role in ('Admin', '1admin', 'admin-x', '', 'a' * 33):
            with self.subTest(role=role), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                EnvironmentConfig(id='dev', auth_profiles={role: profile})

    def test_environment_merge_secrets_cascades_auth_profiles(self) -> None:
        old = EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'auth_profiles': {
                    'admin': {'kind': 'bearer', 'token': 'old-admin'},
                    'member': {'kind': 'api_key', 'token': 'old-member'},
                },
            }
        )
        incoming = EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'auth_profiles': {
                    'admin': {'kind': 'bearer', 'token': None},
                    'readonly': {'kind': 'bearer', 'token': 'readonly-token'},
                },
            }
        )
        merged = incoming.merge_secrets(old)
        self.assertEqual(merged.auth_profiles['admin'].token, 'old-admin')
        self.assertNotIn('member', merged.auth_profiles)
        self.assertEqual(
            merged.auth_profiles['readonly'].token, 'readonly-token'
        )

    def test_old_snapshot_without_auth_profiles_is_compatible(self) -> None:
        env = EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'base_url': 'http://example.test',
                'variables': {'PLAIN': 'value'},
            }
        )
        self.assertEqual(dict(env.auth_profiles), {})
        self.assertEqual(env.to_dict()['auth_profiles'], {})
        self.assertEqual(env.masked_dict()['auth_profiles'], {})
        merged = env.merge_secrets(
            EnvironmentConfig(id='dev', variables={'PLAIN': 'old'})
        )
        self.assertEqual(dict(merged.auth_profiles), {})

    def test_hook_relative_url_and_auth_role_validation(self) -> None:
        rel_hook = HookConfig(url='/_test/cleanup', method='DELETE', auth_role='admin')
        self.assertEqual(rel_hook.url, '/_test/cleanup')
        self.assertEqual(rel_hook.auth_role, 'admin')
        self.assertEqual(rel_hook.to_dict()['auth_role'], 'admin')
        self.assertEqual(rel_hook.masked_dict()['auth_role'], 'admin')

        wild_hook = HookConfig(url='/_test/cleanup', auth_role='*')
        self.assertEqual(wild_hook.auth_role, '*')

        for bad_role in ('Admin', '1abc', 'bad-role'):
            with self.subTest(bad_role=bad_role), self.assertRaises(
                InvalidEnvironmentConfig
            ):
                HookConfig(url='/_test/cleanup', auth_role=bad_role)

        # before_run 不能指定 auth_role
        with self.assertRaises(InvalidEnvironmentConfig):
            EnvironmentConfig.from_dict(
                {
                    'id': 'dev',
                    'base_url': 'http://example.test',
                    'hooks': {
                        'before_run': {
                            'url': '/_test/reset',
                            'auth_role': 'admin',
                        }
                    },
                    'auth_profiles': {
                        'admin': {'kind': 'bearer', 'token': 'tok'}
                    },
                }
            )

        # after_run 指定了不存在的角色
        with self.assertRaises(InvalidEnvironmentConfig):
            EnvironmentConfig.from_dict(
                {
                    'id': 'dev',
                    'base_url': 'http://example.test',
                    'hooks': {
                        'after_run': {
                            'url': '/_test/cleanup',
                            'auth_role': 'ghost',
                        }
                    },
                    'auth_profiles': {
                        'admin': {'kind': 'bearer', 'token': 'tok'}
                    },
                }
            )

    def test_auth_profile_register_fields_mask_and_merge(self) -> None:
        old = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': '/auth/login',
                'body': {'username': 'alice', 'password': 'pw'},
                'token_path': 'token',
                'register_url': '/auth/register',
                'register_method': 'put',
                'register_mode': 'always',
                'register_headers': {
                    'X-Admin-Secret': 'old-reg-secret',
                    'X-Trace': 't1',
                },
                'register_body': {
                    'username': 'alice',
                    'password': 'old-reg-password',
                },
            }
        )
        self.assertEqual(old.register_method, 'PUT')
        self.assertEqual(old.register_mode, 'always')
        masked = old.masked_dict()
        self.assertEqual(
            masked['register_headers']['X-Admin-Secret'],
            masked_value('old-reg-secret'),
        )
        self.assertEqual(masked['register_headers']['X-Trace'], 't1')
        self.assertEqual(
            masked['register_body']['password'],
            masked_value('old-reg-password'),
        )

        incoming = AuthProfileConfig.from_dict(
            {
                'kind': 'http_login',
                'login_url': '/auth/login',
                'body': {'username': 'alice', 'password': None},
                'token_path': 'token',
                'register_url': '/auth/register',
                'register_method': 'POST',
                'register_mode': 'on_missing',
                'register_headers': {
                    'X-Admin-Secret': None,
                    'X-Trace': 't2',
                },
                'register_body': {
                    'username': 'alice',
                    'password': REDACTED,
                },
            }
        )
        merged = incoming.merge_secrets(old)
        self.assertEqual(merged.register_headers['X-Admin-Secret'], 'old-reg-secret')
        self.assertEqual(merged.register_headers['X-Trace'], 't2')
        self.assertEqual(merged.to_dict()['register_body']['password'], 'old-reg-password')

        with self.assertRaises(InvalidEnvironmentConfig):
            AuthProfileConfig.from_dict(
                {
                    'kind': 'http_login',
                    'login_url': '/login',
                    'token_path': 'token',
                    'register_mode': 'invalid',
                }
            )

    def test_resolve_bindings_skips_runtime_owned_bindings(self) -> None:
        env = EnvironmentConfig.from_dict(
            {
                'id': 'dev',
                'base_url': 'http://example.test',
                'variables': {
                    'run_id': 'stale',
                    'STSD_TEST_PREFIX': 'stale',
                    'STSD_AUTH_ADMIN_TOKEN': 'stale',
                    'TENANT': 'acme',
                },
                'auth_profiles': {
                    'admin': {'kind': 'bearer', 'token': 'tok'}
                },
            }
        )
        resolved = env.resolve_bindings(
            [
                'base_url',
                'run_id',
                'test_prefix',
                'STSD_RUN_ID',
                'STSD_AUTH_ROLES',
                'STSD_AUTH_ADMIN_HEADERS',
                'STSD_AUTH_ADMIN_TOKEN',
                'TENANT',
            ]
        )
        self.assertEqual(
            resolved, {'base_url': 'http://example.test', 'TENANT': 'acme'}
        )
        with self.assertRaises(InvalidEnvironmentConfig):
            env.resolve_bindings(['base_url', 'missing_var'])
