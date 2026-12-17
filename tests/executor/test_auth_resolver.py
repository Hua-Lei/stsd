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


if __name__ == '__main__':
    unittest.main()
