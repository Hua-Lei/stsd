'''项目环境配置值对象专项测试。'''

from __future__ import annotations

import json
import unittest

from stsd.shared.env_config import (
    REDACTED,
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
