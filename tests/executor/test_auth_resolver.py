'''HttpAuthResolver 的单元测试。'''

from __future__ import annotations

import json
import unittest

import httpx
from stsd.executor.adapters.auth import HttpAuthResolver
from stsd.executor.errors import AuthResolveFailed
from stsd.shared.env_config import EnvironmentConfig


def _environment(
    auth_profiles: dict,
    *,
    base_url: str = 'http://example.test',
) -> EnvironmentConfig:
    return EnvironmentConfig.from_dict(
        {
            'id': 'dev',
            'base_url': base_url,
            'auth_profiles': auth_profiles,
        }
    )


class HttpAuthResolverTest(unittest.TestCase):
    def test_static_bearer_and_api_key_profiles(self) -> None:
        env = _environment(
            {
                'readonly': {
                    'kind': 'api_key',
                    'token': 'api-key-123',
                },
                'admin': {
                    'kind': 'bearer',
                    'token': 'bearer-token-123',
                },
            }
        )
        resolved = HttpAuthResolver().resolve(env, run_id='run-1')
        self.assertEqual(
            json.loads(resolved.env_vars['STSD_AUTH_ADMIN_HEADERS']),
            {'Authorization': 'Bearer bearer-token-123'},
        )
        self.assertEqual(
            resolved.env_vars['STSD_AUTH_ADMIN_TOKEN'],
            'bearer-token-123',
        )
        self.assertEqual(
            json.loads(resolved.env_vars['STSD_AUTH_READONLY_HEADERS']),
            {'X-API-Key': 'api-key-123'},
        )
        self.assertEqual(
            resolved.env_vars['STSD_AUTH_READONLY_TOKEN'],
            'api-key-123',
        )
        self.assertEqual(
            set(resolved.secret_values),
            {
                'bearer-token-123',
                'Bearer bearer-token-123',
                'api-key-123',
            },
        )

    def test_http_login_json_path_with_relative_url(self) -> None:
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            self.assertEqual(
                str(request.url), 'http://example.test/auth/login'
            )
            self.assertEqual(request.method, 'POST')
            self.assertEqual(request.headers['X-Login'], '1')
            self.assertEqual(
                json.loads(request.content),
                {'username': 'alice', 'password': 'secret-password'},
            )
            return httpx.Response(
                200,
                json={'data': {'access_token': 'login-token-123'}},
            )

        env = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'headers': {'X-Login': '1'},
                    'body': {
                        'username': 'alice',
                        'password': 'secret-password',
                    },
                    'token_path': 'data.access_token',
                }
            }
        )
        resolver = HttpAuthResolver(
            httpx.MockTransport(handler)
        )
        resolved = resolver.resolve(env, run_id='run-1')
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            json.loads(resolved.env_vars['STSD_AUTH_ADMIN_HEADERS']),
            {'Authorization': 'Bearer login-token-123'},
        )
        self.assertEqual(
            resolved.env_vars['STSD_AUTH_ADMIN_TOKEN'],
            'login-token-123',
        )
        self.assertIn('login-token-123', resolved.secret_values)
        self.assertIn('Bearer login-token-123', resolved.secret_values)

    def test_http_login_absolute_url_and_cookie_extraction(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(
                str(request.url), 'https://login.example.test/session'
            )
            return httpx.Response(
                200,
                headers=[
                    ('Set-Cookie', 'session=session-123; Path=/'),
                    ('Set-Cookie', 'theme=dark; Path=/'),
                ],
                json={'ok': True},
            )

        transport = httpx.MockTransport(handler)
        specific = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': 'https://login.example.test/session',
                    'extract_mode': 'cookie',
                    'cookie_name': 'session',
                }
            },
            base_url='',
        )
        resolved = HttpAuthResolver(transport).resolve(
            specific, run_id='run-1'
        )
        self.assertEqual(
            json.loads(resolved.env_vars['STSD_AUTH_ADMIN_HEADERS']),
            {'Cookie': 'session=session-123'},
        )
        self.assertEqual(
            resolved.env_vars['STSD_AUTH_ADMIN_TOKEN'],
            'session=session-123',
        )

        wildcard = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': 'https://login.example.test/session',
                    'extract_mode': 'cookie',
                    'cookie_name': '*',
                }
            },
            base_url='',
        )
        resolved = HttpAuthResolver(transport).resolve(
            wildcard, run_id='run-1'
        )
        self.assertEqual(
            json.loads(resolved.env_vars['STSD_AUTH_ADMIN_HEADERS']),
            {'Cookie': 'session=session-123; theme=dark'},
        )

    def test_non_2xx_failure_does_not_leak_secrets(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={
                    'error': 'bad password secret-password',
                    'token': 'login-token-should-not-leak',
                },
            )

        env = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'body': {
                        'username': 'alice',
                        'password': 'secret-password',
                    },
                    'token_path': 'data.access_token',
                }
            }
        )
        with self.assertRaises(AuthResolveFailed) as raised:
            HttpAuthResolver(httpx.MockTransport(handler)).resolve(
                env, run_id='run-1'
            )
        failure = raised.exception
        self.assertEqual(failure.role, 'admin')
        self.assertIn('401', failure.reason)
        for secret in (
            'secret-password',
            'login-token-should-not-leak',
            'bad password',
        ):
            self.assertNotIn(secret, failure.reason)
            self.assertNotIn(secret, str(failure))

    def test_missing_path_cookie_and_non_string_token_fail(self) -> None:
        cases = [
            (
                {
                    'login_url': '/login',
                    'token_path': 'data.missing',
                },
                {'data': {'access_token': 'token-123'}},
                "token_path 'data.missing'",
            ),
            (
                {
                    'login_url': '/login',
                    'token_path': 'data.token',
                },
                {'data': {'token': 123}},
                "token_path 'data.token'",
            ),
            (
                {
                    'login_url': '/login',
                    'extract_mode': 'cookie',
                    'cookie_name': 'session',
                },
                {'data': {}},
                "cookie 'session'",
            ),
        ]
        for profile, response_body, expected in cases:
            with self.subTest(profile=profile):

                def handler(
                    request: httpx.Request,
                    body: dict = response_body,
                ) -> httpx.Response:
                    return httpx.Response(200, json=body)

                env = _environment(
                    {'admin': {'kind': 'http_login', **profile}}
                )
                with self.assertRaises(AuthResolveFailed) as raised:
                    HttpAuthResolver(
                        httpx.MockTransport(handler)
                    ).resolve(env, run_id='run-1')
                self.assertEqual(raised.exception.role, 'admin')
                self.assertIn(expected, raised.exception.reason)
                self.assertNotIn('password', raised.exception.reason)

    def test_timeout_and_network_failure_raise_auth_resolve_failed(self) -> None:
        def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout('timed out', request=request)

        env = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': '/login',
                    'token_path': 'data.token',
                }
            }
        )
        with self.assertRaises(AuthResolveFailed) as raised:
            HttpAuthResolver(
                httpx.MockTransport(timeout_handler)
            ).resolve(env, run_id='run-1')
        self.assertIn('timeout', raised.exception.reason)

        def network_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError('connection refused', request=request)

        with self.assertRaises(AuthResolveFailed) as raised:
            HttpAuthResolver(
                httpx.MockTransport(network_handler)
            ).resolve(env, run_id='run-1')
        self.assertEqual(raised.exception.role, 'admin')
        self.assertNotIn('password', raised.exception.reason)

    def test_relative_login_url_requires_base_url(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError('should not send request')

        env = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': '/login',
                    'token_path': 'data.token',
                }
            },
            base_url='',
        )
        with self.assertRaises(AuthResolveFailed) as raised:
            HttpAuthResolver(httpx.MockTransport(handler)).resolve(
                env, run_id='run-1'
            )
        self.assertIn('base_url', raised.exception.reason)

    def test_register_on_missing_registers_and_retries_login(self) -> None:
        sequence: list[tuple[str, str, dict]] = []
        registered = False

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal registered
            payload = json.loads(request.content) if request.content else {}
            sequence.append((request.method, request.url.path, payload))
            if request.url.path == '/auth/login':
                if not registered:
                    return httpx.Response(401, json={'error': 'user missing'})
                return httpx.Response(200, json={'data': {'token': 'tok-after-reg'}})
            if request.url.path == '/auth/register':
                registered = True
                return httpx.Response(201, json={'ok': True})
            raise AssertionError(f'unexpected path {request.url.path}')

        env = _environment(
            {
                'user_a': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'body': {'username': 'alice', 'password': 'pw'},
                    'token_path': 'data.token',
                    'register_url': '/auth/register',
                    'register_mode': 'on_missing',
                }
            }
        )
        resolved = HttpAuthResolver(httpx.MockTransport(handler)).resolve(
            env, run_id='run-1'
        )
        self.assertEqual(
            [item[:2] for item in sequence],
            [
                ('POST', '/auth/login'),
                ('POST', '/auth/register'),
                ('POST', '/auth/login'),
            ],
        )
        self.assertEqual(sequence[1][2], {'username': 'alice', 'password': 'pw'})
        self.assertEqual(
            resolved.env_vars['STSD_AUTH_USER_A_TOKEN'], 'tok-after-reg'
        )
        self.assertEqual(resolved.env_vars['STSD_AUTH_ROLES'], 'user_a')
        self.assertEqual(
            dict(resolved.role_headers['user_a']),
            {'Authorization': 'Bearer tok-after-reg'},
        )

    def test_register_always_tolerates_409_and_renders_templates(self) -> None:
        calls: list[tuple[str, dict]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content) if request.content else {}
            calls.append((request.url.path, payload))
            if request.url.path == '/auth/register':
                return httpx.Response(409, json={'error': 'already exists'})
            return httpx.Response(200, json={'token': 'tok-ok'})

        env = _environment(
            {
                'ephemeral': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'body': {
                        'username': '{{test_prefix}}_user',
                        'password': 'secret',
                    },
                    'token_path': 'token',
                    'register_url': '/auth/register',
                    'register_mode': 'always',
                    'register_body': {
                        'username': '{{test_prefix}}_user',
                        'run': '{{run_id}}',
                        'password': 'secret',
                    },
                }
            }
        )
        resolved = HttpAuthResolver(httpx.MockTransport(handler)).resolve(
            env, run_id='AbCd1234Ef'
        )
        self.assertEqual(
            calls,
            [
                (
                    '/auth/register',
                    {
                        'username': 'stsd_abcd1234_user',
                        'run': 'AbCd1234Ef',
                        'password': 'secret',
                    },
                ),
                (
                    '/auth/login',
                    {
                        'username': 'stsd_abcd1234_user',
                        'password': 'secret',
                    },
                ),
            ],
        )
        self.assertEqual(resolved.env_vars['STSD_AUTH_EPHEMERAL_TOKEN'], 'tok-ok')

    def test_register_failure_does_not_leak_secrets(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == '/auth/login':
                return httpx.Response(404, json={'error': 'no user'})
            return httpx.Response(
                500, json={'error': 'register crashed super-secret-pw'}
            )

        env = _environment(
            {
                'admin': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'body': {'username': 'admin', 'password': 'super-secret-pw'},
                    'token_path': 'token',
                    'register_url': '/auth/register',
                }
            }
        )
        with self.assertRaises(AuthResolveFailed) as raised:
            HttpAuthResolver(httpx.MockTransport(handler)).resolve(
                env, run_id='run-1'
            )
        self.assertIn('register failed with HTTP 500', raised.exception.reason)
        self.assertNotIn('super-secret-pw', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
