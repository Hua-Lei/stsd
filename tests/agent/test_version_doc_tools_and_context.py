'''Agent 版本文档工具与上下文装配测试（fake 端口，不连数据库）。'''

from __future__ import annotations

import json
import unittest
from typing import Any, cast

from stsd.agent import context, tools
from stsd.agent.deps import AgentDeps, AgentSettings
from stsd.agent.errors import ToolFailure
from stsd.agent.records import (
    DocumentLookupResult,
    ProjectDocument,
    ProjectDocumentSummary,
    ProjectInfo,
    RevisionDetail,
)
from stsd.agent.state import ContextReference

PROJECT_ID = 'proj_1'


def openapi_text(
    title: str = 'Demo', *, paths: tuple[str, ...] = ('/orders',)
) -> str:
    operations = {
        path: {
            'get': {
                'summary': f'读取 {path}',
                'description': 'RAW_OPENAPI_MARKER',
                'tags': ['order'],
                'requestBody': {
                    'content': {
                        'application/json': {
                            'schema': {
                                '$ref': '#/components/schemas/Order'
                            }
                        }
                    }
                },
                'responses': {'200': {'description': 'ok'}},
            }
        }
        for path in paths
    }
    return json.dumps(
        {
            'openapi': '3.0.3',
            'info': {'title': title, 'version': '1'},
            'servers': [{'url': 'https://api.example.com'}],
            'components': {
                'securitySchemes': {'bearer': {'type': 'http'}},
                'schemas': {
                    'Order': {
                        'type': 'object',
                        'properties': {
                            'item': {'$ref': '#/components/schemas/Item'}
                        },
                    },
                    'Item': {'type': 'object'},
                },
            },
            'security': [{'bearer': []}],
            'paths': operations,
        }
    )


def requirements_document(
    doc_id: str = 'doc-req', text: str = '需求正文', name: str = '需求'
) -> ProjectDocument:
    return ProjectDocument(
        doc_id=doc_id, name=name, kind='requirements', text=text
    )


def openapi_document(
    doc_id: str = 'doc-oa',
    name: str = '接口',
    text: str | None = None,
) -> ProjectDocument:
    return ProjectDocument(
        doc_id=doc_id, name=name, kind='openapi', text=text or openapi_text()
    )


class FakeProjects:
    def __init__(self, documents: list[ProjectDocument] | None = None) -> None:
        self.documents = documents or [requirements_document()]
        self.versions = ['v1']

    def get_project(self, project_id: str) -> ProjectInfo | None:
        if project_id != PROJECT_ID:
            return None
        return ProjectInfo(project_id=PROJECT_ID, name='Demo')

    def list_versions(self, project_id: str) -> tuple[str, ...]:
        return tuple(self.versions)

    def get_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocument, ...] | None:
        if proj_ver not in self.versions:
            return None
        return tuple(self.documents)

    def list_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocumentSummary, ...] | None:
        documents = self.get_version_docs(project_id, proj_ver)
        if documents is None:
            return None
        return tuple(
            ProjectDocumentSummary(
                doc_id=document.doc_id,
                name=document.name,
                kind=document.kind,
                char_count=len(document.text),
            )
            for document in documents
        )

    def get_version_doc(
        self, project_id: str, proj_ver: str, doc_id: str
    ) -> DocumentLookupResult:
        documents = self.get_version_docs(project_id, proj_ver)
        if documents is None:
            return DocumentLookupResult(version_exists=False)
        for document in documents:
            if document.doc_id == doc_id:
                return DocumentLookupResult(
                    version_exists=True, document=document
                )
        return DocumentLookupResult(version_exists=True)


class FakeLibrary:
    def __init__(self) -> None:
        self.details: dict[tuple[str, int], RevisionDetail] = {}

    def get_section_tree(self, project_id: str, section_id: str | None):
        return ()

    def find_section_path(self, project_id: str, section_id: str):
        return None

    def get_testpoint_latest(self, project_id: str, testpoint_id: str):
        return None

    def get_testpoint_detail(
        self, project_id: str, testpoint_id: str, revision_ver: int
    ):
        return self.details.get((testpoint_id, revision_ver))

    def get_implementation_files(self, testpoint_id: str, revision_ver: int):
        return None


class FakeRuns:
    def get_run(self, project_id: str, run_id: str):
        return None

    def list_runs(self, project_id: str, task_id: str | None = None,
                  limit: int = 50):
        return ()


def tool_context(
    projects: FakeProjects, *, settings: AgentSettings | None = None
) -> tools.ToolContext:
    return tools.ToolContext(
        actor_id='actor-1',
        project_id=PROJECT_ID,
        projects=projects,
        library=cast(Any, FakeLibrary()),
        runs=cast(Any, FakeRuns()),
        writer=cast(Any, None),
        tasks=cast(Any, None),
        settings=settings or AgentSettings(),
    )


def execute(name: str, context_value: tools.ToolContext, args: dict) -> dict:
    spec = tools.find_tool(name, has_trials=False)
    assert spec is not None, name
    return dict(spec.execute(context_value, args))


class VersionDocToolsTest(unittest.TestCase):
    def test_list_version_docs_returns_directory(self) -> None:
        projects = FakeProjects(
            [
                requirements_document('doc-r', '需求', name='需求一'),
                openapi_document('doc-o'),
            ]
        )
        result = execute(
            'list_version_docs', tool_context(projects), {'proj_ver': 'v1'}
        )
        self.assertEqual(result['proj_ver'], 'v1')
        self.assertEqual(
            [
                (item['doc_id'], item['kind'], item['char_count'])
                for item in result['documents']
            ],
            [
                ('doc-r', 'requirements', 2),
                ('doc-o', 'openapi', len(openapi_text())),
            ],
        )

    def test_get_requirements_document_returns_full_text(self) -> None:
        text = '需求正文' * 100 + 'TAIL'
        projects = FakeProjects([requirements_document('doc-r', text)])
        result = execute(
            'get_version_doc',
            tool_context(projects),
            {'proj_ver': 'v1', 'doc_id': 'doc-r'},
        )
        self.assertEqual(result['text'], text)
        self.assertTrue(result['text'].endswith('TAIL'))
        self.assertNotIn('truncated', result)

    def test_get_legacy_long_document_marks_truncated(self) -> None:
        text = '长需求' * 300
        projects = FakeProjects([requirements_document('doc-r', text)])
        settings = AgentSettings(docs_char_limit=200)
        result = execute(
            'get_version_doc',
            tool_context(projects, settings=settings),
            {'proj_ver': 'v1', 'doc_id': 'doc-r'},
        )
        self.assertTrue(result['truncated'])
        self.assertEqual(result['text'], text)

    def test_get_openapi_document_returns_guidance(self) -> None:
        projects = FakeProjects([openapi_document('doc-o')])
        result = execute(
            'get_version_doc',
            tool_context(projects),
            {'proj_ver': 'v1', 'doc_id': 'doc-o'},
        )
        self.assertEqual(result['kind'], 'openapi')
        self.assertEqual(result['endpoint_count'], 1)
        self.assertNotIn('text', result)
        self.assertIn('list_openapi_endpoints', result['message'])

    def test_get_document_errors(self) -> None:
        projects = FakeProjects([requirements_document('doc-r')])
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'get_version_doc',
                tool_context(projects),
                {'proj_ver': 'v9', 'doc_id': 'doc-r'},
            )
        self.assertEqual(caught.exception.code, 'PROJECT_VERSION_NOT_FOUND')
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'get_version_doc',
                tool_context(projects),
                {'proj_ver': 'v1', 'doc_id': 'missing'},
            )
        self.assertEqual(caught.exception.code, 'DOCUMENT_NOT_FOUND')


class OpenAPIToolsTest(unittest.TestCase):
    def projects(self) -> FakeProjects:
        return FakeProjects(
            [
                requirements_document('doc-r'),
                openapi_document(
                    'doc-a', '接口一', openapi_text('A', paths=('/a',))
                ),
                openapi_document(
                    'doc-b',
                    '接口二',
                    openapi_text('B', paths=('/a', '/b')),
                ),
            ]
        )

    def test_list_endpoints_aggregates_all_openapi_documents(self) -> None:
        result = execute(
            'list_openapi_endpoints',
            tool_context(self.projects()),
            {'proj_ver': 'v1'},
        )
        self.assertEqual(result['total_endpoints'], 3)
        self.assertEqual(
            [item['doc_id'] for item in result['documents']],
            ['doc-a', 'doc-b'],
        )
        self.assertEqual(
            [(item['doc_id'], item['path']) for item in result['endpoints']],
            [('doc-a', '/a'), ('doc-b', '/a'), ('doc-b', '/b')],
        )
        self.assertEqual(
            result['endpoints'][0]['tags'], ['order']
        )

    def test_list_endpoints_single_document_and_filter(self) -> None:
        result = execute(
            'list_openapi_endpoints',
            tool_context(self.projects()),
            {'proj_ver': 'v1', 'doc_id': 'doc-b', 'tag': 'ORDER'},
        )
        self.assertEqual(result['total_endpoints'], 2)
        self.assertEqual(result['documents'][0]['doc_id'], 'doc-b')

    def test_list_endpoints_rejects_non_openapi_document(self) -> None:
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'list_openapi_endpoints',
                tool_context(self.projects()),
                {'proj_ver': 'v1', 'doc_id': 'doc-r'},
            )
        self.assertEqual(caught.exception.code, 'INVALID_ARGUMENT')

    def test_list_endpoints_requires_openapi_document(self) -> None:
        projects = FakeProjects([requirements_document('doc-r')])
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'list_openapi_endpoints',
                tool_context(projects),
                {'proj_ver': 'v1'},
            )
        self.assertEqual(caught.exception.code, 'OPENAPI_NOT_FOUND')

    def test_list_endpoints_invalid_openapi(self) -> None:
        projects = FakeProjects(
            [openapi_document('doc-bad', text='not a document')]
        )
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'list_openapi_endpoints',
                tool_context(projects),
                {'proj_ver': 'v1'},
            )
        self.assertEqual(caught.exception.code, 'INVALID_OPENAPI')

    def test_get_endpoint_with_doc_id(self) -> None:
        result = execute(
            'get_openapi_endpoint',
            tool_context(self.projects()),
            {'proj_ver': 'v1', 'method': 'get', 'path': '/a', 'doc_id': 'doc-a'},
        )
        self.assertEqual(result['doc_id'], 'doc-a')
        self.assertEqual(result['doc_name'], '接口一')
        self.assertEqual(result['method'], 'GET')
        self.assertEqual(
            set(result['schemas']),
            {'#/components/schemas/Order', '#/components/schemas/Item'},
        )
        self.assertEqual(result['effective_security'], [{'bearer': []}])

    def test_get_endpoint_single_aggregate_match(self) -> None:
        result = execute(
            'get_openapi_endpoint',
            tool_context(self.projects()),
            {'proj_ver': 'v1', 'method': 'GET', 'path': '/b'},
        )
        self.assertEqual(result['doc_id'], 'doc-b')

    def test_get_endpoint_ambiguous_across_documents(self) -> None:
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'get_openapi_endpoint',
                tool_context(self.projects()),
                {'proj_ver': 'v1', 'method': 'GET', 'path': '/a'},
            )
        self.assertEqual(caught.exception.code, 'AMBIGUOUS_ENDPOINT')
        message = caught.exception.message
        self.assertIn('doc-a', message)
        self.assertIn('doc-b', message)

    def test_get_endpoint_not_found(self) -> None:
        with self.assertRaises(ToolFailure) as caught:
            execute(
                'get_openapi_endpoint',
                tool_context(self.projects()),
                {'proj_ver': 'v1', 'method': 'GET', 'path': '/missing'},
            )
        self.assertEqual(caught.exception.code, 'ENDPOINT_NOT_FOUND')

    def test_get_endpoint_marks_truncation(self) -> None:
        settings = AgentSettings(docs_char_limit=200)
        result = execute(
            'get_openapi_endpoint',
            tool_context(self.projects(), settings=settings),
            {'proj_ver': 'v1', 'method': 'GET', 'path': '/a', 'doc_id': 'doc-a'},
        )
        self.assertTrue(result['truncated'])


class ContextAssemblyTest(unittest.TestCase):
    def deps(
        self,
        projects: FakeProjects,
        *,
        settings: AgentSettings | None = None,
        library: FakeLibrary | None = None,
    ) -> AgentDeps:
        return AgentDeps(
            projects=projects,
            library=cast(Any, library or FakeLibrary()),
            runs=cast(Any, FakeRuns()),
            writer=cast(Any, None),
            tasks=cast(Any, None),
            llm=cast(Any, None),
            settings=settings or AgentSettings(),
        )

    def test_project_version_injects_directory_and_catalogs(self) -> None:
        projects = FakeProjects(
            [
                requirements_document('doc-r1', '需求正文一', '需求一'),
                requirements_document('doc-r2', '需求正文二', '需求二'),
                openapi_document(
                    'doc-a', '接口一', openapi_text('A', paths=('/a',))
                ),
                openapi_document(
                    'doc-b', '接口二', openapi_text('B', paths=('/b',))
                ),
            ]
        )
        prepared = context.ContextAssembler(self.deps(projects)).assemble(
            PROJECT_ID,
            (ContextReference(kind='project_version', target_id='v1'),),
        )
        body = prepared.hydrated
        self.assertIn('## 版本文档目录', body)
        self.assertIn('doc-r1', body)
        self.assertIn('doc-r2', body)
        self.assertIn('需求正文一', body)
        self.assertIn('需求正文二', body)
        self.assertIn('doc-a', body)
        self.assertIn('doc-b', body)
        self.assertIn('GET /a', body)
        self.assertIn('GET /b', body)
        self.assertNotIn('RAW_OPENAPI_MARKER', body)
        self.assertNotIn('"openapi": "3.0.3"', body)

    def test_project_version_large_requirements_degrade_to_directory(self) -> None:
        projects = FakeProjects(
            [
                requirements_document('doc-r1', '长需求一' * 100),
                requirements_document('doc-r2', '长需求二' * 100),
                openapi_document('doc-a'),
            ]
        )
        settings = AgentSettings(docs_char_limit=300)
        prepared = context.ContextAssembler(
            self.deps(projects, settings=settings)
        ).assemble(
            PROJECT_ID,
            (ContextReference(kind='project_version', target_id='v1'),),
        )
        body = prepared.hydrated
        self.assertIn('## 版本文档目录', body)
        self.assertIn('超过内联阈值', body)
        self.assertIn('get_version_doc', body)
        self.assertNotIn('长需求一' * 100, body)
        self.assertIn('GET /orders', body)

    def test_catalog_respects_global_endpoint_limit(self) -> None:
        paths = tuple(f'/item/{index}' for index in range(85))
        projects = FakeProjects(
            [
                openapi_document('doc-a', '接口一', openapi_text('A', paths=paths)),
            ]
        )
        prepared = context.ContextAssembler(self.deps(projects)).assemble(
            PROJECT_ID,
            (ContextReference(kind='project_version', target_id='v1'),),
        )
        catalog_lines = [
            line
            for line in prepared.hydrated.splitlines()
            if line.startswith('  - GET /item/')
        ]
        self.assertEqual(len(catalog_lines), 80)
        self.assertIn('只内联前 80 条', prepared.hydrated)

    def test_testpoint_revision_injects_openapi_catalog_only(self) -> None:
        projects = FakeProjects(
            [
                requirements_document('doc-r', '需求正文'),
                openapi_document('doc-a', '接口一'),
            ]
        )
        library = FakeLibrary()
        library.details[('tp_1', 1)] = RevisionDetail(
            testpoint_id='tp_1',
            project_id=PROJECT_ID,
            revision_ver=1,
            name='登录用例',
            description='描述',
            implementation=None,
            proj_ver='v1',
            status='frozen',
            testpoint_deleted=False,
        )
        prepared = context.ContextAssembler(
            self.deps(projects, library=library)
        ).assemble(
            PROJECT_ID,
            (
                ContextReference(
                    kind='testpoint_revision',
                    target_id='tp_1',
                    revision_ver=1,
                ),
            ),
        )
        body = prepared.hydrated
        self.assertIn('登录用例', body)
        self.assertIn('doc-a', body)
        self.assertIn('GET /orders', body)
        self.assertNotIn('RAW_OPENAPI_MARKER', body)
        self.assertNotIn('需求正文', body)

    def test_invalid_openapi_degrades(self) -> None:
        projects = FakeProjects(
            [
                requirements_document('doc-r', '需求'),
                openapi_document('doc-bad', text='不是文档'),
            ]
        )
        prepared = context.ContextAssembler(self.deps(projects)).assemble(
            PROJECT_ID,
            (ContextReference(kind='project_version', target_id='v1'),),
        )
        self.assertIn('OpenAPI 解析失败', prepared.hydrated)


if __name__ == '__main__':
    unittest.main()
