'''bootstrap / AppContext / 模块装配入口的契约测试。

tests/ 被 .gitignore 忽略，本文件用于开发期验证，不属于交付代码。
'''

from __future__ import annotations

import inspect
import tempfile
import unittest
from dataclasses import FrozenInstanceError, fields
from pathlib import Path

from stsd.access import (
    AccessApp,
    AddProjectVersion,
    CreateProject,
    CreateUser,
    Document,
    UserInfo,
)
from stsd.access.adapters import orm as access_orm
from stsd.agent import AgentApp
from stsd.bootstrap import AppContext, bootstrap
from stsd.config import get_engine, get_session_factory
from stsd.executor import Executor
from stsd.library import (
    AddTestPoint,
    CreateSection,
    LibraryApp,
)
from stsd.library import (
    ProjectVersionNotFound as LibVersionNotFound,
)
from stsd.library.adapters import orm as library_orm
from stsd.shared.events import MessageBus, NullPublisher


class BootstrapTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp.name) / 'test.db'
        self.engine = get_engine(f'sqlite:///{db_path}')
        access_orm.metadata.create_all(self.engine)
        library_orm.metadata.create_all(self.engine)
        self.sf = get_session_factory(self.engine)
        self.ctx = bootstrap(session_factory=self.sf)

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def test_app_context_is_frozen_and_hides_infrastructure(self) -> None:
        self.assertIsInstance(self.ctx, AppContext)
        self.assertIsInstance(self.ctx.access, AccessApp)
        self.assertIsInstance(self.ctx.library, LibraryApp)
        self.assertIsInstance(self.ctx.executor, Executor)
        self.assertIsInstance(self.ctx.agent, AgentApp)

        names = {field.name for field in fields(AppContext)}
        self.assertEqual(
            names,
            {
                'publisher',
                'auth',
                'access',
                'library',
                'task',
                'executor',
                'agent',
                'purge_project_data',
            },
        )
        self.assertFalse(hasattr(self.ctx, 'access_uow'))
        self.assertFalse(hasattr(self.ctx, 'library_uow'))

        infra = {
            'uow',
            'session',
            'session_factory',
            'publisher',
            'lookup',
            'project_versions',
        }
        for app in (self.ctx.access, self.ctx.library):
            self.assertFalse({f.name for f in fields(app)} & infra)

        with self.assertRaises(FrozenInstanceError):
            self.ctx.publisher = NullPublisher()

    def test_use_cases_are_command_only(self) -> None:
        for app in (self.ctx.access, self.ctx.library, self.ctx.agent):
            for field in fields(app):
                with self.subTest(app=type(app).__name__, name=field.name):
                    signature = inspect.signature(getattr(app, field.name))
                    self.assertEqual(
                        list(signature.parameters), ['command']
                    )

    def test_default_publisher(self) -> None:
        self.assertIsInstance(self.ctx.publisher, MessageBus)

    def test_custom_publisher_is_kept(self) -> None:
        publisher = NullPublisher()
        ctx = bootstrap(
            session_factory=self.sf,
            publisher=publisher,
        )
        self.assertIs(ctx.publisher, publisher)

    def test_start_mappers_is_idempotent(self) -> None:
        # 测试类之外已经启动过；bootstrap 再调用不应报错。
        access_orm.start_mappers()
        library_orm.start_mappers()
        bootstrap(session_factory=self.sf)
        self.assertTrue(access_orm.mapper_registry.mappers)
        self.assertTrue(library_orm.mapper_registry.mappers)

    def test_app_context_use_cases_work_without_uow(self) -> None:
        user = self.ctx.access.create_user(
            CreateUser(actor_id='u1', user_info=UserInfo(name='Alice', password='pw-1'))
        )
        project = self.ctx.access.create_project(
            CreateProject(
                actor_id=user.user_id,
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
        self.ctx.access.add_project_version(
            AddProjectVersion(
                actor_id=user.user_id,
                project_id=project.project_id,
                proj_ver='v1',
                docs=[Document('requirements', '需求')],
            )
        )
        section = self.ctx.library.create_section(
            CreateSection(
                actor_id=user.user_id,
                project_id=project.project_id,
                parent_id=None,
                name='模块',
            )
        )
        testpoint = self.ctx.library.add_testpoint(
            AddTestPoint(
                actor_id=user.user_id,
                project_id=project.project_id,
                section_id=section.node_id,
                name='测试点',
                proj_ver='v1',
            )
        )
        self.assertEqual(testpoint.latest_revision_ver, 1)

        with self.assertRaises(LibVersionNotFound):
            self.ctx.library.add_testpoint(
                AddTestPoint(
                    actor_id=user.user_id,
                    project_id=project.project_id,
                    section_id=section.node_id,
                    name='测试点2',
                    proj_ver='v9',
                )
            )

if __name__ == '__main__':
    unittest.main()
