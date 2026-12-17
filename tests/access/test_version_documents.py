'''Access 版本多文档写入校验与读接口测试。'''

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from stsd.access import (
    AddProjectVersion,
    AddProjectVersionDocument,
    CreateProject,
    Document,
    DocumentNotFound,
    GetProjectVersion,
    GetProjectVersionDocument,
    InvalidArgument,
    ListProjectVersionDocuments,
    ProjectNotFound,
    ProjectVersionNotFound,
    RemoveProjectVersionDocument,
    ReplaceProjectVersionDocs,
    UpdateProjectVersionDocument,
    build_access_app,
)
from stsd.access.adapters import orm as access_orm
from stsd.access.domain.model import REQUIREMENTS_MAX_CHARS
from stsd.config import get_engine, get_session_factory

ACTOR = 'actor-1'


def requirements(text: str, name: str = '') -> Document:
    return Document('requirements', text, name=name)


def valid_openapi(title: str = 'Demo') -> str:
    return json.dumps(
        {
            'openapi': '3.0.3',
            'info': {'title': title, 'version': '1'},
            'paths': {'/ping': {'get': {'summary': 'Ping'}}},
        }
    )


class VersionDocumentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        access_orm.start_mappers()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / 'access.db'
        self.engine = get_engine(f'sqlite:///{self.db_path}')
        access_orm.metadata.create_all(self.engine)
        session_factory = get_session_factory(self.engine)
        self.access = build_access_app(session_factory)
        self.project = self.access.create_project(
            CreateProject(
                actor_id=ACTOR,
                project_name='Demo',
                web_config={
                    'default_env_id': 'default',
                    'environments': [
                        {
                            'id': 'default',
                            'name': '默认环境',
                            'base_url': 'https://example.test',
                        }
                    ],
                },
            )
        )
        self.project_id = self.project.project_id

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def add_version(
        self, docs: list[Document], proj_ver: str = 'v1'
    ):
        return self.access.add_project_version(
            AddProjectVersion(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver=proj_ver,
                docs=docs,
            )
        )

    def list_documents(self, proj_ver: str = 'v1'):
        return self.access.list_project_version_documents(
            ListProjectVersionDocuments(
                project_id=self.project_id, proj_ver=proj_ver
            )
        )

    def get_document(self, doc_id: str, proj_ver: str = 'v1'):
        return self.access.get_project_version_document(
            GetProjectVersionDocument(
                project_id=self.project_id, proj_ver=proj_ver, doc_id=doc_id
            )
        )

    # ------------------------------------------------------------------
    # 多文档目录与单文档读写
    # ------------------------------------------------------------------
    def test_version_holds_multiple_documents_of_each_kind(self) -> None:
        version = self.add_version(
            [
                requirements('需求一', name='登录需求'),
                requirements('需求二'),
                Document('openapi', valid_openapi('订单接口'), name='订单接口'),
                Document('openapi', valid_openapi('支付接口')),
            ]
        )
        self.assertEqual(len(version.docs), 4)
        self.assertEqual(len({doc.doc_id for doc in version.docs}), 4)
        by_name = {doc.name for doc in version.docs}
        self.assertEqual(
            by_name, {'登录需求', 'requirements', '订单接口', 'openapi'}
        )

        summaries = self.list_documents()
        self.assertEqual(len(summaries), 4)
        self.assertEqual(
            {summary.kind for summary in summaries},
            {'requirements', 'openapi'},
        )
        self.assertTrue(all(summary.char_count > 0 for summary in summaries))
        self.assertFalse(hasattr(summaries[0], 'text'))

    def test_get_single_document_by_doc_id(self) -> None:
        version = self.add_version([requirements('需求一', name='R1')])
        doc_id = version.docs[0].doc_id
        document = self.get_document(doc_id)
        self.assertEqual(document.doc_id, doc_id)
        self.assertEqual(document.name, 'R1')
        self.assertEqual(document.text, '需求一')

    def test_update_single_document(self) -> None:
        version = self.add_version([requirements('旧内容', name='旧名称')])
        doc_id = version.docs[0].doc_id
        updated = self.access.update_project_version_document(
            UpdateProjectVersionDocument(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                doc_id=doc_id,
                text='新内容',
                name='新名称',
            )
        )
        document = self.get_document(doc_id)
        self.assertEqual(document.text, '新内容')
        self.assertEqual(document.name, '新名称')
        self.assertEqual(updated.docs[0].doc_id, doc_id)

        unchanged = self.access.update_project_version_document(
            UpdateProjectVersionDocument(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                doc_id=doc_id,
                text='再改内容',
            )
        )
        document = self.get_document(doc_id)
        self.assertEqual(document.text, '再改内容')
        self.assertEqual(document.name, '新名称')
        self.assertEqual(unchanged.docs[0].name, '新名称')

    def test_add_and_remove_single_document(self) -> None:
        version = self.add_version([requirements('需求一')])
        added = self.access.add_project_version_document(
            AddProjectVersionDocument(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                kind='openapi',
                text=valid_openapi(),
                name='接口文档',
            )
        )
        self.assertEqual(len(added.docs), 2)
        doc_id = added.docs[1].doc_id
        self.assertEqual(self.get_document(doc_id).kind, 'openapi')

        removed = self.access.remove_project_version_document(
            RemoveProjectVersionDocument(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                doc_id=doc_id,
            )
        )
        self.assertEqual(len(removed.docs), 1)

        # 不存在时按幂等处理。
        again = self.access.remove_project_version_document(
            RemoveProjectVersionDocument(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                doc_id=doc_id,
            )
        )
        self.assertEqual(len(again.docs), 1)

    def test_bulk_replace_supports_doc_id_and_rejects_duplicates(self) -> None:
        version = self.add_version(
            [requirements('需求一'), requirements('需求二')]
        )
        kept = version.docs[0].doc_id
        replaced = self.access.replace_project_version_docs(
            ReplaceProjectVersionDocs(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                docs=[
                    Document(
                        'requirements', '保留', doc_id=kept, name='保留'
                    ),
                    requirements('新增'),
                ],
            )
        )
        self.assertIn(kept, {doc.doc_id for doc in replaced.docs})
        self.assertEqual(len(replaced.docs), 2)

        with self.assertRaises(InvalidArgument):
            self.access.replace_project_version_docs(
                ReplaceProjectVersionDocs(
                    actor_id=ACTOR,
                    project_id=self.project_id,
                    proj_ver='v1',
                    docs=[
                        Document('requirements', 'A', doc_id='same'),
                        Document('requirements', 'B', doc_id='same'),
                    ],
                )
            )

    # ------------------------------------------------------------------
    # 写时校验
    # ------------------------------------------------------------------
    def test_requirements_length_boundary(self) -> None:
        self.add_version(
            [requirements('a' * REQUIREMENTS_MAX_CHARS)], proj_ver='v-ok'
        )
        with self.assertRaises(InvalidArgument):
            self.add_version(
                [requirements('a' * (REQUIREMENTS_MAX_CHARS + 1))],
                proj_ver='v-too-long',
            )

    def test_requirements_length_checked_on_single_document_write(self) -> None:
        version = self.add_version([requirements('需求')])
        with self.assertRaises(InvalidArgument):
            self.access.update_project_version_document(
                UpdateProjectVersionDocument(
                    actor_id=ACTOR,
                    project_id=self.project_id,
                    proj_ver='v1',
                    doc_id=version.docs[0].doc_id,
                    text='a' * (REQUIREMENTS_MAX_CHARS + 1),
                )
            )
        with self.assertRaises(InvalidArgument):
            self.access.add_project_version_document(
                AddProjectVersionDocument(
                    actor_id=ACTOR,
                    project_id=self.project_id,
                    proj_ver='v1',
                    kind='requirements',
                    text='a' * (REQUIREMENTS_MAX_CHARS + 1),
                )
            )

    def test_invalid_openapi_is_rejected_on_write(self) -> None:
        for text in ('plain text', '{"paths": {}}', '[]'):
            with self.subTest(text=text[:20]):
                with self.assertRaises(InvalidArgument):
                    self.add_version(
                        [Document('openapi', text)],
                        proj_ver=f'bad-{len(text)}',
                    )

    # ------------------------------------------------------------------
    # 错误与兼容
    # ------------------------------------------------------------------
    def test_missing_document_raises(self) -> None:
        self.add_version([requirements('需求一')])
        with self.assertRaises(DocumentNotFound):
            self.get_document('missing')
        with self.assertRaises(DocumentNotFound):
            self.access.update_project_version_document(
                UpdateProjectVersionDocument(
                    actor_id=ACTOR,
                    project_id=self.project_id,
                    proj_ver='v1',
                    doc_id='missing',
                    text='内容',
                )
            )

    def test_project_and_version_errors(self) -> None:
        self.add_version([requirements('需求一')])
        with self.assertRaises(ProjectNotFound):
            self.access.list_project_version_documents(
                ListProjectVersionDocuments(
                    project_id='missing', proj_ver='v1'
                )
            )
        with self.assertRaises(ProjectVersionNotFound):
            self.access.list_project_version_documents(
                ListProjectVersionDocuments(
                    project_id=self.project_id, proj_ver='v9'
                )
            )
        with self.assertRaises(ProjectVersionNotFound):
            self.access.get_project_version_document(
                GetProjectVersionDocument(
                    project_id=self.project_id,
                    proj_ver='v9',
                    doc_id='x',
                )
            )

    def test_legacy_documents_json_is_readable_and_deletable(self) -> None:
        self.add_version([requirements('占位')])
        legacy = json.dumps(
            [
                {'kind': 'requirements', 'text': '旧需求'},
                {'kind': 'openapi', 'text': '旧接口'},
            ],
            ensure_ascii=False,
        )
        connection = sqlite3.connect(self.db_path)
        connection.execute(
            "update project_versions set docs=? where proj_ver='v1'",
            (legacy,),
        )
        connection.commit()
        connection.close()

        version = self.access.get_project_version(
            GetProjectVersion(project_id=self.project_id, proj_ver='v1')
        )
        self.assertEqual(
            [doc.doc_id for doc in version.docs], ['legacy-0', 'legacy-1']
        )
        self.assertEqual(
            [doc.name for doc in version.docs], ['requirements', 'openapi']
        )
        summaries = self.list_documents()
        self.assertEqual(
            [summary.doc_id for summary in summaries],
            ['legacy-0', 'legacy-1'],
        )
        removed = self.access.remove_project_version_document(
            RemoveProjectVersionDocument(
                actor_id=ACTOR,
                project_id=self.project_id,
                proj_ver='v1',
                doc_id='legacy-0',
            )
        )
        self.assertEqual([doc.doc_id for doc in removed.docs], ['legacy-1'])


if __name__ == '__main__':
    unittest.main()
