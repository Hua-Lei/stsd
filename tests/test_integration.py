'''集成层适配器的契约测试。

tests/ 被 .gitignore 忽略，本文件用于开发期验证，不属于交付代码。
'''

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from stsd.access import (
    GetProject,
    GetProjectVersion,
    ProjectNotFound,
    ProjectVersionNotFound,
    ProjectVersionView,
    ProjectView,
)
from stsd.integration.access import (
    AccessProjectConfigLookup,
    AccessProjectVersionLookup,
)
from stsd.integration.task_reader import PlanningTaskReader
from stsd.task.planning import TaskItemView, TaskView

VIEW = ProjectVersionView(
    project_id='project-1',
    proj_ver='v1',
    docs=(),
    created_at=datetime.now(UTC),
)

PROJECT_VIEW = ProjectView(
    project_id='project-1',
    name='Demo',
    web_config={'base_url': 'https://example.test', 'timeout': 10},
    created_at=datetime.now(UTC),
)


class AccessProjectVersionLookupTest(unittest.TestCase):
    def test_existing_version_returns_true_and_passes_coordinates(self) -> None:
        calls: list[GetProjectVersion] = []

        def read(command: GetProjectVersion) -> ProjectVersionView:
            calls.append(command)
            return VIEW

        lookup = AccessProjectVersionLookup(read)
        self.assertTrue(lookup.project_version_exists('project-1', 'v1'))
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            (calls[0].project_id, calls[0].proj_ver), ('project-1', 'v1')
        )

    def test_missing_project_or_version_returns_false(self) -> None:
        for error in (
            ProjectNotFound('project-1'),
            ProjectVersionNotFound('project-1', 'v1'),
        ):
            with self.subTest(error=type(error).__name__):

                def read(
                    command: GetProjectVersion, exc: Exception = error
                ) -> ProjectVersionView:
                    raise exc

                lookup = AccessProjectVersionLookup(read)
                self.assertFalse(
                    lookup.project_version_exists('project-1', 'v1')
                )

    def test_other_errors_are_not_swallowed(self) -> None:
        def read(command: GetProjectVersion) -> ProjectVersionView:
            raise RuntimeError('unexpected')

        lookup = AccessProjectVersionLookup(read)
        with self.assertRaises(RuntimeError):
            lookup.project_version_exists('project-1', 'v1')


class AccessProjectConfigLookupTest(unittest.TestCase):
    def test_existing_project_returns_config_and_passes_id(self) -> None:
        calls: list[GetProject] = []

        def read(command: GetProject) -> ProjectView:
            calls.append(command)
            return PROJECT_VIEW

        lookup = AccessProjectConfigLookup(read)
        config = lookup.get_web_config('project-1')
        self.assertEqual(
            config,
            {'base_url': 'https://example.test', 'timeout': 10},
        )
        self.assertIsNot(config, PROJECT_VIEW.web_config)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].project_id, 'project-1')

    def test_missing_project_returns_none(self) -> None:
        def read(command: GetProject) -> ProjectView:
            raise ProjectNotFound('project-1')

        lookup = AccessProjectConfigLookup(read)
        self.assertIsNone(lookup.get_web_config('project-1'))

    def test_other_errors_are_not_swallowed(self) -> None:
        def read(command: GetProject) -> ProjectView:
            raise RuntimeError('unexpected')

        lookup = AccessProjectConfigLookup(read)
        with self.assertRaises(RuntimeError):
            lookup.get_web_config('project-1')


TASK_VIEW = TaskView(
    task_id='task-1',
    project_id='project-1',
    project_version='v0.1',
    title='Demo',
    status='LOCKED',
    rev=1,
    item_count=2,
    created_at=None,
    updated_at=None,
    items=(
        TaskItemView(seq=1, testpoint_id='tp-1', revision_ver=1, name='用例一'),
        TaskItemView(seq=2, testpoint_id='tp-2', revision_ver=3, name='用例二'),
    ),
)


class PlanningTaskReaderTest(unittest.TestCase):
    def test_maps_task_view_to_executor_task_detail(self) -> None:
        calls: list[str] = []

        def read(task_id: str) -> TaskView:
            calls.append(task_id)
            return TASK_VIEW

        reader = PlanningTaskReader(read)
        detail = reader.get_task('task-1')

        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail.task_id, 'task-1')
        self.assertEqual(detail.project_id, 'project-1')
        self.assertEqual(detail.project_version, 'v0.1')
        self.assertEqual(detail.status, 'LOCKED')
        self.assertEqual(
            [(item.seq, item.testpoint_id, item.revision_ver)
             for item in detail.items],
            [(1, 'tp-1', 1), (2, 'tp-2', 3)],
        )
        self.assertEqual(calls, ['task-1'])

    def test_missing_task_returns_none(self) -> None:
        reader = PlanningTaskReader(lambda task_id: None)
        self.assertIsNone(reader.get_task('missing'))


if __name__ == '__main__':
    unittest.main()
