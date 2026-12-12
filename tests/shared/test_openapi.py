'''共享 OpenAPI 解析模块的单元测试（纯逻辑，无数据库）。'''

from __future__ import annotations

import json
import unittest

from stsd.shared.openapi import (
    InvalidOpenAPISpec,
    get_openapi_endpoint,
    parse_openapi,
    summarize_openapi,
    validate_openapi_text,
)


def sample_spec() -> dict:
    return {
        'openapi': '3.0.3',
        'info': {'title': '订单平台', 'version': '1.2.0'},
        'servers': [
            {'url': 'https://api.example.com'},
            {'url': 'https://sandbox.example.com'},
        ],
        'components': {
            'securitySchemes': {
                'bearerAuth': {'type': 'http', 'scheme': 'bearer'},
                'apiKeyAuth': {'type': 'apiKey', 'in': 'header', 'name': 'X-Key'},
            },
            'schemas': {
                'Order': {
                    'type': 'object',
                    'properties': {
                        'item': {'$ref': '#/components/schemas/Item'},
                    },
                },
                'Item': {
                    'type': 'object',
                    'properties': {
                        'parent': {'$ref': '#/components/schemas/Order'},
                    },
                },
            },
            'parameters': {
                'Page': {'name': 'page', 'in': 'query'},
            },
            'requestBodies': {
                'OrderBody': {
                    'content': {
                        'application/json': {
                            'schema': {
                                '$ref': '#/components/schemas/Order'
                            }
                        }
                    }
                }
            },
        },
        'security': [{'bearerAuth': []}],
        'paths': {
            '/orders': {
                'parameters': [
                    {'name': 'page', 'in': 'query', 'schema': {'type': 'string'}}
                ],
                'post': {
                    'summary': '创建订单',
                    'description': '创建订单并返回订单号',
                    'operationId': 'createOrder',
                    'tags': ['order', 'write'],
                    'deprecated': False,
                    'parameters': [
                        {
                            'name': 'page',
                            'in': 'query',
                            'schema': {'type': 'integer'},
                        },
                        {'$ref': '#/components/parameters/Page'},
                    ],
                    'requestBody': {'$ref': '#/components/requestBodies/OrderBody'},
                    'security': [],
                    'responses': {'200': {'description': 'ok'}},
                },
            },
            '/orders/{id}': {
                'get': {
                    'summary': '订单详情',
                    'operationId': 'getOrder',
                    'tags': ['order'],
                    'deprecated': True,
                    'security': [{'apiKeyAuth': []}],
                },
            },
            '/health': {
                'get': {
                    'summary': '健康检查',
                    'operationId': 'healthCheck',
                    'tags': ['ops'],
                },
            },
        },
    }


class ParseOpenAPITest(unittest.TestCase):
    def test_json_document_is_parsed(self) -> None:
        document = parse_openapi(json.dumps(sample_spec()))
        self.assertEqual(document['openapi'], '3.0.3')

    def test_yaml_document_is_parsed(self) -> None:
        text = '''
openapi: 3.1.0
info:
  title: YAML 平台
  version: "1"
paths:
  /ping:
    get:
      summary: Ping
'''
        overview = summarize_openapi(text)
        self.assertEqual(overview.spec_version, '3.1.0')
        self.assertEqual(overview.title, 'YAML 平台')

    def test_swagger_2_document_is_parsed(self) -> None:
        text = json.dumps(
            {
                'swagger': '2.0',
                'info': {'title': '旧平台', 'version': '1'},
                'host': 'api.example.com',
                'basePath': '/v1',
                'schemes': ['https'],
                'securityDefinitions': {
                    'key': {'type': 'apiKey', 'name': 'X-Key', 'in': 'header'}
                },
                'security': [{'key': []}],
                'paths': {'/ping': {'get': {'summary': 'Ping'}}},
            }
        )
        overview = summarize_openapi(text)
        self.assertEqual(overview.spec_version, '2.0')
        self.assertEqual(overview.servers, ('https://api.example.com/v1',))
        self.assertEqual(set(overview.security_schemes), {'key'})

    def test_invalid_documents_raise(self) -> None:
        cases = {
            'not json or yaml': 'key: [unclosed',
            'root list': '[]',
            'missing paths': '{"openapi": "3.0.3"}',
            'paths not object': '{"openapi": "3.0.3", "paths": []}',
            'missing version field': '{"paths": {}}',
            'empty text': '   ',
        }
        for label, text in cases.items():
            with self.subTest(label):
                with self.assertRaises(InvalidOpenAPISpec):
                    parse_openapi(text)

    def test_validate_openapi_text_is_a_thin_wrapper(self) -> None:
        validate_openapi_text(json.dumps(sample_spec()))
        with self.assertRaises(InvalidOpenAPISpec):
            validate_openapi_text('plain text')


class SummarizeOpenAPITest(unittest.TestCase):
    def test_overview_extracts_metadata(self) -> None:
        overview = summarize_openapi(json.dumps(sample_spec()))
        self.assertEqual(overview.spec_version, '3.0.3')
        self.assertEqual(overview.title, '订单平台')
        self.assertEqual(overview.version, '1.2.0')
        self.assertEqual(
            overview.servers,
            ('https://api.example.com', 'https://sandbox.example.com'),
        )
        self.assertEqual(set(overview.security_schemes), {'bearerAuth', 'apiKeyAuth'})
        self.assertEqual(overview.default_security, ({'bearerAuth': []},))

    def test_endpoints_are_sorted_by_path_and_method(self) -> None:
        overview = summarize_openapi(json.dumps(sample_spec()))
        self.assertEqual(
            [(item.path, item.method) for item in overview.endpoints],
            [
                ('/health', 'GET'),
                ('/orders', 'POST'),
                ('/orders/{id}', 'GET'),
            ],
        )
        order = overview.endpoints[1]
        self.assertEqual(order.summary, '创建订单')
        self.assertEqual(order.operation_id, 'createOrder')
        self.assertEqual(order.tags, ('order', 'write'))
        self.assertFalse(order.deprecated)
        self.assertTrue(overview.endpoints[2].deprecated)

    def test_tag_filter_is_case_insensitive(self) -> None:
        overview = summarize_openapi(json.dumps(sample_spec()), tag='ORDER')
        self.assertEqual(
            [(item.path, item.method) for item in overview.endpoints],
            [('/orders', 'POST'), ('/orders/{id}', 'GET')],
        )

    def test_keyword_matches_path_summary_and_operation_id(self) -> None:
        for keyword, expected in (
            ('health', [('/health', 'GET')]),
            ('订单详情', [('/orders/{id}', 'GET')]),
            ('createorder', [('/orders', 'POST')]),
            ('创建订单并返回订单号', [('/orders', 'POST')]),
        ):
            with self.subTest(keyword):
                overview = summarize_openapi(
                    json.dumps(sample_spec()), keyword=keyword
                )
                self.assertEqual(
                    [(item.path, item.method) for item in overview.endpoints],
                    expected,
                )


class GetOpenAPIEndpointTest(unittest.TestCase):
    def test_parameters_are_merged_and_operation_level_wins(self) -> None:
        detail = get_openapi_endpoint(
            json.dumps(sample_spec()), 'post', '/orders'
        )
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail.method, 'POST')
        parameters = detail.operation['parameters']
        page = [
            parameter
            for parameter in parameters
            if parameter.get('name') == 'page'
        ]
        self.assertEqual(page[0]['schema'], {'type': 'integer'})
        self.assertEqual(len(page), 1)
        ref_names = {
            parameter.get('$ref')
            for parameter in parameters
            if '$ref' in parameter
        }
        self.assertEqual(ref_names, {'#/components/parameters/Page'})

    def test_nested_and_cyclic_refs_are_collected_once(self) -> None:
        detail = get_openapi_endpoint(
            json.dumps(sample_spec()), 'POST', '/orders'
        )
        assert detail is not None
        self.assertEqual(
            set(detail.schemas),
            {
                '#/components/requestBodies/OrderBody',
                '#/components/schemas/Order',
                '#/components/schemas/Item',
                '#/components/parameters/Page',
            },
        )

    def test_operation_security_overrides_global(self) -> None:
        detail = get_openapi_endpoint(
            json.dumps(sample_spec()), 'POST', '/orders'
        )
        assert detail is not None
        self.assertEqual(detail.effective_security, ())
        self.assertEqual(detail.security_schemes, {})

        detail = get_openapi_endpoint(
            json.dumps(sample_spec()), 'GET', '/orders/{id}'
        )
        assert detail is not None
        self.assertEqual(
            detail.effective_security, ({'apiKeyAuth': []},)
        )
        self.assertEqual(set(detail.security_schemes), {'apiKeyAuth'})

    def test_swagger_2_definitions_are_collected(self) -> None:
        text = json.dumps(
            {
                'swagger': '2.0',
                'info': {'title': '旧平台', 'version': '1'},
                'paths': {
                    '/orders': {
                        'post': {
                            'parameters': [
                                {
                                    'in': 'body',
                                    'name': 'body',
                                    'schema': {'$ref': '#/definitions/Order'},
                                }
                            ],
                        }
                    }
                },
                'definitions': {
                    'Order': {
                        'type': 'object',
                        'properties': {
                            'item': {'$ref': '#/definitions/Item'}
                        },
                    },
                    'Item': {'type': 'string'},
                },
            }
        )
        detail = get_openapi_endpoint(text, 'POST', '/orders')
        assert detail is not None
        self.assertEqual(
            set(detail.schemas),
            {'#/definitions/Order', '#/definitions/Item'},
        )

    def test_unresolved_and_external_refs_are_ignored(self) -> None:
        text = json.dumps(
            {
                'openapi': '3.0.3',
                'info': {'title': 'T', 'version': '1'},
                'paths': {
                    '/x': {
                        'get': {
                            'parameters': [
                                {'$ref': '#/components/parameters/Missing'},
                                {'$ref': 'https://example.com/schema.json'},
                            ]
                        }
                    }
                },
            }
        )
        detail = get_openapi_endpoint(text, 'GET', '/x')
        assert detail is not None
        self.assertEqual(detail.schemas, {})

    def test_recursive_yaml_alias_does_not_hang(self) -> None:
        text = (
            'openapi: 3.0.3\n'
            'info: {title: T, version: "1"}\n'
            'paths:\n'
            '  /x:\n'
            '    get:\n'
            '      summary: X\n'
            '      x-loop: &loop\n'
            '        - *loop\n'
        )
        detail = get_openapi_endpoint(text, 'GET', '/x')
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail.schemas, {})

    def test_missing_endpoint_returns_none(self) -> None:
        text = json.dumps(sample_spec())
        self.assertIsNone(get_openapi_endpoint(text, 'GET', '/missing'))
        self.assertIsNone(get_openapi_endpoint(text, 'delete', '/orders'))


if __name__ == '__main__':
    unittest.main()
