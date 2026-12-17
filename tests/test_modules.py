'''本地集成测试：验证 Access 与用例库按 docs/ 的规则协作。

tests/ 被 .gitignore 忽略，本文件用于开发期验证，不属于交付代码。
运行：.venv/bin/python -m unittest tests.test_modules -v
'''

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from stsd.access import (
    AddProjectVersion,
    AddUserToProject,
    CreateProject,
    CreateUser,
    Document,
    DuplicateProjectVersion,
    GetProject,
    GetProjectMembers,
    GetProjectVersion,
    GetUserProjects,
    ListProjectVersions,
    ProjectNotFound,
    ProjectVersionNotFound,
    UserInfo,
    UserNotFound,
    add_project_version,
    add_user_to_project,
    create_project,
    create_user,
    get_project,
    get_project_members,
    get_project_version,
    get_user_projects,
    list_project_versions,
)
from stsd.access import (
    SqlAlchemyUnitOfWork as AccessUnitOfWork,
)
from stsd.access.adapters import orm as access_orm
from stsd.bootstrap import bootstrap
from stsd.config import get_engine, get_session_factory
from stsd.library import (
    AddTestPoint,
    AuditAndFreeze,
    CreateSection,
    DeleteNode,
    GetImplementationFiles,
    GetSectionTree,
    GetTestPointDetail,
    ImplementationFileMissing,
    ImplementationInvalid,
    ImplementationRequired,
    NodeDeleted,
    NodeNotFound,
    NotASection,
    NotATestPoint,
    ReviseTestPoint,
    RevisionDetail,
    RevisionFrozen,
    RevisionNotFound,
    SetImplementation,
    audit_and_freeze,
    create_section,
    delete_node,
    get_implementation_files,
    get_section_tree,
    get_testpoint_detail,
    set_implementation,
)
from stsd.library import (
    ProjectVersionNotFound as LibVersionNotFound,
)
from stsd.library import (
    SqlAlchemyUnitOfWork as LibraryUnitOfWork,
)
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import (
    PytestImplementation,
    hash_content,
    package_from_files,
)


class ModuleIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        access_orm.start_mappers()
        library_orm.start_mappers()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp.name) / 'test.db'
        self.engine = get_engine(f'sqlite:///{db_path}')
        access_orm.metadata.create_all(self.engine)
        library_orm.metadata.create_all(self.engine)
        self.sf = get_session_factory(self.engine)

        self.actor = 'actor-1'
        self.files = LocalFileStore(Path(self._tmp.name) / 'files')
        self.ctx = bootstrap(
            session_factory=self.sf,
            file_store=self.files,
        )
        self.access_uow = lambda: AccessUnitOfWork(self.sf)
        self.library_uow = lambda: LibraryUnitOfWork(
            self.sf, files=self.files
        )

        self.user = self.access(
            create_user,
            CreateUser(
                actor_id=self.actor,
                user_info=UserInfo(name='Alice', email='alice@example.com', password='pw-1'),
            ),
        )
        self.project = self.access(
            create_project,
            CreateProject(
                actor_id=self.actor,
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
            ),
        )
        self.version = self.access(
            add_project_version,
            AddProjectVersion(
                actor_id=self.actor,
                project_id=self.project.project_id,
                proj_ver='v1',
                docs=[
                    Document('requirements', '需求原文'),
                    Document(
                        'openapi',
                        '{"openapi": "3.0.3", "info": {"title": "Demo", "version": "1"}, "paths": {}}',
                    ),
                ],
            ),
        )
        self.access(
            add_user_to_project,
            AddUserToProject(
                actor_id=self.actor,
                project_id=self.project.project_id,
                target_user_id=self.user.user_id,
            ),
        )

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def access(self, function, command):
        return function(self.access_uow(), command)

    def library(self, function, command):
        return function(self.library_uow(), command)

    def implementation(self, content='def test_ok():\n    assert True\n'):
        files = {'tests/test_demo.py': content}
        implementation = PytestImplementation(
            source=package_from_files(files),
            python_version='3.14',
            main_file='tests/test_demo.py',
            inputs=('base_url',),
        )
        return implementation, files

    def apply_implementation(self, testpoint_id, revision_ver, content=...):
        if content is ...:
            implementation, files = self.implementation()
        else:
            implementation, files = self.implementation(content)
        return self.library(
            set_implementation,
            SetImplementation(
                actor_id=self.actor,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                implementation=implementation,
                files=files,
            ),
        )

    def new_testpoint(self, name='测试点'):
        section = self.ctx.library.create_section(
            CreateSection(
                actor_id=self.actor,
                project_id=self.project.project_id,
                parent_id=None,
                name='模块',
            )
        )
        return self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor,
                project_id=self.project.project_id,
                section_id=section.node_id,
                name=name,
                proj_ver='v1',
            )
        )

    # -- Access -------------------------------------------------------------
    def test_access_reads(self) -> None:
        projects = self.access(
            get_user_projects, GetUserProjects(user_id=self.user.user_id)
        )
        self.assertEqual([p.project_id for p in projects],
                         [self.project.project_id])
        self.assertEqual(
            projects[0].web_config['environments'][0]['base_url'],
            'https://example.test',
        )

        project = self.access(
            get_project, GetProject(project_id=self.project.project_id)
        )
        self.assertEqual(project.project_id, self.project.project_id)
        self.assertEqual(
            project.web_config['environments'][0]['base_url'],
            'https://example.test',
        )
        self.assertEqual(
            self.ctx.access.get_project(
                GetProject(project_id=self.project.project_id)
            ),
            project,
        )
        with self.assertRaises(ProjectNotFound):
            self.access(
                get_project, GetProject(project_id='missing-project')
            )

        members = self.access(
            get_project_members,
            GetProjectMembers(project_id=self.project.project_id),
        )
        self.assertEqual(len(members), 1)
        self.assertEqual(members[0].name, 'Alice')

        versions = self.access(
            list_project_versions,
            ListProjectVersions(project_id=self.project.project_id),
        )
        self.assertEqual(versions, ['v1'])

        version = self.access(
            get_project_version,
            GetProjectVersion(
                project_id=self.project.project_id, proj_ver='v1'
            ),
        )
        self.assertEqual([d.kind for d in version.docs],
                         ['requirements', 'openapi'])
        self.assertEqual(version.docs[0].text, '需求原文')

    def test_access_version_is_immutable_and_unique(self) -> None:
        with self.assertRaises(DuplicateProjectVersion):
            self.access(
                add_project_version,
                AddProjectVersion(
                    actor_id=self.actor,
                    project_id=self.project.project_id,
                    proj_ver='v1',
                    docs=[Document('requirements', '新的需求')],
                ),
            )
        with self.assertRaises(ProjectVersionNotFound):
            self.access(
                get_project_version,
                GetProjectVersion(
                    project_id=self.project.project_id, proj_ver='v2'
                ),
            )
        with self.assertRaises(ProjectNotFound):
            self.access(
                list_project_versions,
                ListProjectVersions(project_id='missing-project'),
            )
        with self.assertRaises(UserNotFound):
            self.access(
                get_user_projects, GetUserProjects(user_id='missing-user')
            )

    def test_add_member_is_idempotent(self) -> None:
        self.access(
            add_user_to_project,
            AddUserToProject(
                actor_id=self.actor,
                project_id=self.project.project_id,
                target_user_id=self.user.user_id,
            ),
        )
        members = self.access(
            get_project_members,
            GetProjectMembers(project_id=self.project.project_id),
        )
        self.assertEqual(len(members), 1)

    def test_creator_is_implicit_member(self) -> None:
        # 创建者自动成为项目成员，项目列表与成员列表都能看到。
        other = self.access(
            create_user,
            CreateUser(
                actor_id='other-actor', user_info=UserInfo(name='Bob', password='pw-2')
            ),
        )
        project = self.access(
            create_project,
            CreateProject(
                actor_id=other.user_id,
                project_name='Other',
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
            ),
        )
        self.assertEqual(
            [
                view.project_id
                for view in self.access(
                    get_user_projects,
                    GetUserProjects(user_id=other.user_id),
                )
            ],
            [project.project_id],
        )
        self.assertEqual(
            len(
                self.access(
                    get_project_members,
                    GetProjectMembers(project_id=project.project_id),
                )
            ),
            1,
        )

    # -- 用例库 -------------------------------------------------------------
    def test_library_revision_lifecycle(self) -> None:
        root = self.library(
            create_section,
            CreateSection(
                actor_id=self.actor,
                project_id=self.project.project_id,
                parent_id=None,
                name='模块',
            ),
        )
        child = self.library(
            create_section,
            CreateSection(
                actor_id=self.actor,
                project_id=self.project.project_id,
                parent_id=root.node_id,
                name='子模块',
            ),
        )
        tp = self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor,
                project_id=self.project.project_id,
                section_id=child.node_id,
                name='登录成功',
                proj_ver='v1',
                description='登录接口的正常路径',
            ),
        )
        self.assertEqual(tp.latest_revision_ver, 1)
        self.assertEqual(tp.latest_revision_status, 'draft')
        self.assertIsNone(tp.latest_frozen_revision_ver)

        tree = self.library(
            get_section_tree,
            GetSectionTree(
                project_id=self.project.project_id, section_id=root.node_id
            ),
        )
        self.assertEqual([n.node_type for n in tree], ['section'])
        self.assertEqual(tree[0].name, '子模块')

        detail = self.library(
            get_testpoint_detail,
            GetTestPointDetail(testpoint_id=tp.node_id, revision_ver=1),
        )
        self.assertIsNone(detail.implementation)
        self.assertEqual(detail.description, '登录接口的正常路径')
        self.assertEqual(detail.status, 'draft')
        self.assertFalse(detail.testpoint_deleted)

        with self.assertRaises(ImplementationRequired):
            self.library(
                audit_and_freeze,
                AuditAndFreeze(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    revision_ver=1,
                ),
            )

        self.apply_implementation(
            tp.node_id, 1, 'def test_one():\n    assert True\n'
        )
        updated = self.apply_implementation(
            tp.node_id, 1, 'def test_two():\n    assert True\n'
        )
        self.assertIsNotNone(updated.implementation)
        self.assertEqual(
            updated.implementation.source.files[0].content_hash,
            hash_content('def test_two():\n    assert True\n'),
        )
        stored = self.library(
            get_implementation_files,
            GetImplementationFiles(testpoint_id=tp.node_id, revision_ver=1),
        )
        self.assertEqual(
            stored['tests/test_demo.py'],
            'def test_two():\n    assert True\n',
        )

        frozen = self.library(
            audit_and_freeze,
            AuditAndFreeze(
                actor_id=self.actor,
                testpoint_id=tp.node_id,
                revision_ver=1,
            ),
        )
        self.assertEqual(frozen.status, 'frozen')
        tree = self.library(
            get_section_tree,
            GetSectionTree(
                project_id=self.project.project_id, section_id=child.node_id
            ),
        )
        self.assertEqual(tree[0].latest_revision_ver, 1)
        self.assertEqual(tree[0].latest_revision_status, 'frozen')
        self.assertEqual(tree[0].latest_frozen_revision_ver, 1)
        with self.assertRaises(RevisionFrozen):
            self.apply_implementation(
                tp.node_id, 1, 'def test_three():\n    assert True\n'
            )
        with self.assertRaises(RevisionFrozen):
            self.library(
                audit_and_freeze,
                AuditAndFreeze(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    revision_ver=1,
                ),
            )

        # 内容未变：不产生新修订。
        unchanged = self.ctx.library.revise_testpoint(
            ReviseTestPoint(
                actor_id=self.actor,
                testpoint_id=tp.node_id,
                proj_ver='v1',
                revision_detail=RevisionDetail(
                    name='登录成功', description='登录接口的正常路径'
                ),
            ),
        )
        self.assertEqual(unchanged.revision_ver, 1)
        self.assertEqual(unchanged.status, 'frozen')

        revised = self.ctx.library.revise_testpoint(
            ReviseTestPoint(
                actor_id=self.actor,
                testpoint_id=tp.node_id,
                proj_ver='v1',
                revision_detail=RevisionDetail(
                    name='登录成功', description='补充描述'
                ),
            ),
        )
        self.assertEqual(revised.revision_ver, 2)
        self.assertEqual(revised.status, 'draft')
        self.assertIsNone(revised.implementation)

        self.apply_implementation(
            tp.node_id, 2, 'def test_revised():\n    assert True\n'
        )
        latest_frozen = self.library(
            audit_and_freeze,
            AuditAndFreeze(
                actor_id=self.actor,
                testpoint_id=tp.node_id,
                revision_ver=2,
            ),
        )
        self.assertEqual(latest_frozen.status, 'frozen')

        # 省略 revision_ver 时取最新已冻结修订。
        by_default = self.library(
            get_testpoint_detail,
            GetTestPointDetail(testpoint_id=tp.node_id),
        )
        self.assertEqual(by_default.revision_ver, 2)
        self.assertEqual(by_default.proj_ver, 'v1')

    def test_library_delete_keeps_frozen_revision_readable(self) -> None:
        section = self.library(
            create_section,
            CreateSection(
                actor_id=self.actor,
                project_id=self.project.project_id,
                parent_id=None,
                name='待删除',
            ),
        )
        tp = self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor,
                project_id=self.project.project_id,
                section_id=section.node_id,
                name='测试点',
                proj_ver='v1',
            ),
        )
        self.apply_implementation(
            tp.node_id, 1, 'def test_deleted():\n    assert True\n'
        )
        self.library(
            audit_and_freeze,
            AuditAndFreeze(
                actor_id=self.actor, testpoint_id=tp.node_id, revision_ver=1
            ),
        )

        deleted_ids = self.library(
            delete_node,
            DeleteNode(actor_id=self.actor, node_id=section.node_id),
        )
        self.assertEqual(set(deleted_ids), {section.node_id, tp.node_id})

        detail = self.library(
            get_testpoint_detail,
            GetTestPointDetail(testpoint_id=tp.node_id, revision_ver=1),
        )
        self.assertTrue(detail.testpoint_deleted)
        self.assertEqual(detail.status, 'frozen')
        self.assertIsNotNone(detail.implementation)
        self.assertEqual(
            self.library(
                get_implementation_files,
                GetImplementationFiles(
                    testpoint_id=tp.node_id, revision_ver=1
                ),
            ),
            {
                'tests/test_demo.py': (
                    'def test_deleted():\n    assert True\n'
                )
            },
        )

        self.assertEqual(
            self.library(
                get_section_tree,
                GetSectionTree(
                    project_id=self.project.project_id,
                    section_id=section.node_id,
                ),
            ),
            [],
        )
        with self.assertRaises(NodeDeleted):
            self.apply_implementation(
                tp.node_id, 1, 'def test_deleted_again():\n    assert True\n'
            )
        with self.assertRaises(NodeDeleted):
            self.ctx.library.revise_testpoint(
                ReviseTestPoint(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    proj_ver='v1',
                    revision_detail=RevisionDetail(name='新内容'),
                ),
            )
        with self.assertRaises(NodeDeleted):
            self.library(
                delete_node,
                DeleteNode(actor_id=self.actor, node_id=section.node_id),
            )

    def test_library_validates_parents_and_project_versions(self) -> None:
        section = self.library(
            create_section,
            CreateSection(
                actor_id=self.actor,
                project_id=self.project.project_id,
                parent_id=None,
                name='模块',
            ),
        )
        tp = self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor,
                project_id=self.project.project_id,
                section_id=section.node_id,
                name='测试点',
                proj_ver='v1',
            ),
        )
        with self.assertRaises(NotASection):
            self.library(
                create_section,
                CreateSection(
                    actor_id=self.actor,
                    project_id=self.project.project_id,
                    parent_id=tp.node_id,
                    name='不能挂在测试点下',
                ),
            )
        with self.assertRaises(NotATestPoint):
            self.library(
                get_testpoint_detail,
                GetTestPointDetail(testpoint_id=section.node_id),
            )
        with self.assertRaises(NodeNotFound):
            self.library(
                create_section,
                CreateSection(
                    actor_id=self.actor,
                    project_id=self.project.project_id,
                    parent_id='missing',
                    name='x',
                ),
            )
        with self.assertRaises(LibVersionNotFound):
            self.ctx.library.add_testpoint(
                AddTestPoint(
                    actor_id=self.actor,
                    project_id=self.project.project_id,
                    section_id=section.node_id,
                    name='测试点2',
                    proj_ver='v9',
                ),
            )

        # 未指定 revision_ver 且没有已冻结修订。
        with self.assertRaises(RevisionNotFound):
            self.library(
                get_testpoint_detail,
                GetTestPointDetail(testpoint_id=tp.node_id),
            )

    def test_app_context_injects_project_version_lookup(self) -> None:
        section = self.library(
            create_section,
            CreateSection(
                actor_id=self.actor,
                project_id=self.project.project_id,
                parent_id=None,
                name='模块',
            ),
        )
        # lookup 已固化进 LibraryApp 的用例 Callable，调用方不接触适配器。
        tp = self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=self.actor,
                project_id=self.project.project_id,
                section_id=section.node_id,
                name='测试点',
                proj_ver='v1',
            ),
        )
        self.assertEqual(tp.latest_revision_ver, 1)

        with self.assertRaises(LibVersionNotFound):
            self.ctx.library.add_testpoint(
                AddTestPoint(
                    actor_id=self.actor,
                    project_id=self.project.project_id,
                    section_id=section.node_id,
                    name='测试点2',
                    proj_ver='v9',
                ),
            )


    def test_set_implementation_requires_matching_files(self) -> None:
        tp = self.new_testpoint(name='文件校验')
        implementation, files = self.implementation(
            'def test_original():\n    assert True\n'
        )

        with self.assertRaises(ImplementationInvalid):
            self.library(
                set_implementation,
                SetImplementation(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    revision_ver=1,
                    implementation=implementation,
                    files={
                        'tests/test_demo.py': (
                            'def test_other():\n    assert True\n'
                        )
                    },
                ),
            )

        with self.assertRaises(ImplementationInvalid):
            self.library(
                set_implementation,
                SetImplementation(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    revision_ver=1,
                    implementation=implementation,
                    files={**files, 'tests/extra.py': 'x = 1\n'},
                ),
            )

        two_files = {
            'tests/test_demo.py': 'def test_ok():\n    assert True\n',
            'conftest.py': 'import pytest\n',
        }
        two_file_impl = PytestImplementation(
            source=package_from_files(two_files),
            python_version='3.14',
            main_file='tests/test_demo.py',
            inputs=('base_url',),
        )
        with self.assertRaises(ImplementationInvalid):
            self.library(
                set_implementation,
                SetImplementation(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    revision_ver=1,
                    implementation=two_file_impl,
                    files={'tests/test_demo.py': two_files['tests/test_demo.py']},
                ),
            )

    def test_get_implementation_files_requires_declaration(self) -> None:
        tp = self.new_testpoint(name='无实现')
        with self.assertRaises(ImplementationRequired):
            self.library(
                get_implementation_files,
                GetImplementationFiles(
                    testpoint_id=tp.node_id, revision_ver=1
                ),
            )

    def test_freeze_requires_stored_files(self) -> None:
        tp = self.new_testpoint(name='文件缺失')
        self.apply_implementation(tp.node_id, 1)
        implementation, _ = self.implementation()
        digest = implementation.source.files[0].content_hash.removeprefix(
            'sha256:'
        )
        blob = self.files.root / 'sha256' / digest[:2] / digest
        blob.unlink()

        with self.assertRaises(ImplementationFileMissing):
            self.library(
                audit_and_freeze,
                AuditAndFreeze(
                    actor_id=self.actor,
                    testpoint_id=tp.node_id,
                    revision_ver=1,
                ),
            )


    def test_library_app_wires_implementation_operations(self) -> None:
        tp = self.new_testpoint(name='App 装配')
        implementation, files = self.implementation()
        command = SetImplementation(
            actor_id=self.actor,
            testpoint_id=tp.node_id,
            revision_ver=1,
            implementation=implementation,
            files=files,
        )
        self.assertIsNotNone(
            self.ctx.library.set_implementation(command).implementation
        )
        self.ctx.library.audit_and_freeze(
            AuditAndFreeze(
                actor_id=self.actor,
                testpoint_id=tp.node_id,
                revision_ver=1,
            )
        )
        self.assertEqual(
            self.ctx.library.get_implementation_files(
                GetImplementationFiles(
                    testpoint_id=tp.node_id, revision_ver=1
                )
            ),
            files,
        )


if __name__ == '__main__':
    unittest.main()
