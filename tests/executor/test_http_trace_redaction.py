'''HTTP 留证插件的 Query / JSON Body / 动态凭据脱敏测试。'''

from __future__ import annotations

import json
import os
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from stsd.executor.adapters.platform import _http_traces_plugin as plugin

REDACTED = '***REDACTED***'
DYNAMIC_TOKEN = 'dynamic-secret-123'


class FakeRequest:
    def __init__(self) -> None:
        self.method = 'POST'
        self.url = (
            'http://example.test/api/items?token=query-token-123'
            '&api_key=query-key-123&page=1'
        )
        self.headers = {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer header-token-123',
            'X-Custom-Secret': 'header-secret-123',
            'X-Trace': f'prefix-{DYNAMIC_TOKEN}-suffix',
        }
        self.content = json.dumps(
            {
                'username': 'alice',
                'Password': 'body-password-123',
                'nested': {
                    'access_token': 'body-token-123',
                    'apiKey': 'body-api-key-123',
                    'plain': 'keep-me',
                },
                'echo': DYNAMIC_TOKEN,
            }
        ).encode('utf-8')


class FakeResponse:
    def __init__(self) -> None:
        self.status_code = 200
        self.headers = {
            'Content-Type': 'application/json',
            'Set-Cookie': f'session={DYNAMIC_TOKEN}; Path=/',
            'X-Echo': DYNAMIC_TOKEN,
        }
        self.content = json.dumps(
            {
                'refresh_token': 'response-token-123',
                'data': {
                    'apiKey': 'response-key-123',
                    'plain': 'response-plain',
                },
                'echo': DYNAMIC_TOKEN,
            }
        ).encode('utf-8')


class HttpTraceRedactionTest(unittest.TestCase):
    def setUp(self) -> None:
        plugin._TRACES.clear()

    def tearDown(self) -> None:
        plugin._TRACES.clear()

    def record(self) -> dict:
        with patch.dict(
            os.environ,
            {'STSD_AUTH_ADMIN_TOKEN': DYNAMIC_TOKEN},
        ):
            plugin._remember(
                FakeRequest(), FakeResponse(), time.perf_counter(), None
            )
        return plugin._TRACES[-1]

    def test_url_query_values_are_redacted(self) -> None:
        trace = self.record()
        query = parse_qs(urlsplit(trace['url']).query)
        self.assertEqual(query['token'], [REDACTED])
        self.assertEqual(query['api_key'], [REDACTED])
        self.assertEqual(query['page'], ['1'])
        self.assertNotIn('query-token-123', trace['url'])
        self.assertNotIn('query-key-123', trace['url'])

    def test_headers_are_redacted_including_dynamic_values(self) -> None:
        trace = self.record()
        headers = {
            key.lower(): value
            for key, value in trace['request_headers'].items()
        }
        self.assertEqual(headers['authorization'], REDACTED)
        self.assertEqual(headers['x-custom-secret'], REDACTED)
        self.assertEqual(
            headers['x-trace'], f'prefix-{REDACTED}-suffix'
        )
        response_headers = {
            key.lower(): value
            for key, value in trace['response_headers'].items()
        }
        self.assertEqual(response_headers['set-cookie'], REDACTED)
        self.assertEqual(response_headers['x-echo'], REDACTED)

    def test_json_request_and_response_bodies_are_redacted(self) -> None:
        trace = self.record()
        request_body = json.loads(trace['request_body'])
        self.assertEqual(request_body['Password'], REDACTED)
        self.assertEqual(
            request_body['nested']['access_token'], REDACTED
        )
        self.assertEqual(request_body['nested']['apiKey'], REDACTED)
        self.assertEqual(request_body['nested']['plain'], 'keep-me')
        self.assertEqual(request_body['echo'], REDACTED)
        self.assertEqual(request_body['username'], 'alice')

        response_body = json.loads(trace['response_body'])
        self.assertEqual(response_body['refresh_token'], REDACTED)
        self.assertEqual(response_body['data']['apiKey'], REDACTED)
        self.assertEqual(response_body['data']['plain'], 'response-plain')
        self.assertEqual(response_body['echo'], REDACTED)
        self.assertNotIn(DYNAMIC_TOKEN, trace['request_body'])
        self.assertNotIn(DYNAMIC_TOKEN, trace['response_body'])


if __name__ == '__main__':
    unittest.main()
