'''Agent 跨模块集成适配器与用例库最新修订读接口的契约测试。

tests/ 被 .gitignore 忽略，本文件用于开发期验证，不属于交付代码。
运行：.venv/bin/python -m pytest tests/test_integration_agent.py -q
'''

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from stsd.access import (
    DocumentNotFound,
    DocumentSummaryView,
    DocumentView,
    GetProject,
    GetProjectVersion,
    GetProjectVersionDocument,
    ListProjectVersionDocuments,
    ListProjectVersions,
    ProjectNotFound,
    ProjectVersionNotFound,
    ProjectVersionView,
    ProjectView,
)
from stsd.agent.errors import ToolFailure
from stsd.agent.records import (
    DocumentLookupResult,
    ProjectDocument,
    ProjectDocumentSummary,
    ProjectInfo,
    RevisionDetail,
    RunDetail,
    RunResult,
    RunSummary,
    SectionNode,
    TrialOutcome,
)
from stsd.config import get_engine, get_session_factory
from stsd.executor import ExecError, RevisionOutcome
from stsd.executor import InvalidArgument as ExecInvalidArgument
from stsd.executor import RevisionNotFound as ExecRevisionNotFound
from stsd.executor import TaskNotFound as ExecTaskNotFound
from stsd.executor.errors import (
    BindingUnavailable,
    EnvironmentBuildFailed,
    ExecutionTimeout,
    ImplementationMissing,
    PlatformNotSupported,
    RevisionNotFrozen,
    SandboxBroken,
    TaskNotExecutable,
)
from stsd.integration.agent import (
    AccessProjectContextReader,
    LibraryAgentReader,
    LibraryWriterAdapter,
    ResultsAgentRunReader,
    TrialRunnerAdapter,
)
from stsd.library import (
    AddTestPoint,
    AuditAndFreeze,
    CreateSection,
    DeleteNode,
    GetTestPointDetail,
    GetTestPointLatestRevision,
    ImplementationRequired,
    LibraryError,
    NodeDeleted,
    NodeNotFound,
    NotATestPoint,
    ReviseTestPoint,
    RevisionFrozen,
    RevisionNotFound,
    SectionTreeNode,
    SetImplementation,
    build_library_app,
)
from stsd.library import (
    RevisionDetail as LibraryRevisionDetail,
)
from stsd.library import (
    TestPointDetail as PointDetail,
)
from stsd.library import (
    TestPointTreeNode as PointTreeNode,
)
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import (
    PytestImplementation,
    package_from_files,
)
from stsd.task.results import (
    ResultError,
    RevisionResultView,
    RunView,
)
from stsd.task.results import (
    RunSummary as ResultsRunSummary,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)
PROJECT_ID = 'project-1'


def _unexpected(*args: object, **kwargs: object) -> object:
    raise AssertionError(f'unexpected call: {args!r} {kwargs!r}')


def _raise(error: Exception) -> object:
    raise error


def _section_view(
    node_id: str = 'section-1',
    name: str = '模块',
    parent_id: str | None = None,
) -> SectionTreeNode:
    return SectionTreeNode(
        node_type='section',
        node_id=node_id,
        project_id=PROJECT_ID,
        parent_id=parent_id,
        name=name,
        created_at=NOW,
    )


def _testpoint_view(
    node_id: str = 'testpoint-1',
    name: str = '测试点',
    parent_id: str | None = 'section-1',
) -> PointTreeNode:
    return PointTreeNode(
        node_type='testpoint',
        node_id=node_id,
        project_id=PROJECT_ID,
        parent_id=parent_id,
        name=name,
        latest_revision_ver=2,
        latest_revision_status='draft',
        latest_frozen_revision_ver=1,
        created_at=NOW,
    )


def _detail_view(
    testpoint_id: str = 'testpoint-1',
    project_id: str = PROJECT_ID,
    revision_ver: int = 2,
    status: str = 'draft',
    testpoint_deleted: bool = False,
) -> PointDetail:
    return PointDetail(
        testpoint_id=testpoint_id,
        project_id=project_id,
        revision_ver=revision_ver,
        name='测试点',
        description='描述',
        implementation=None,
        proj_ver='v1',
        status=status,
        testpoint_deleted=testpoint_deleted,
        created_at=NOW,
        created_by='actor-1',
    )


def _pytest_implementation() -> tuple[Implementation, dict[str, str]]:
    files = {'tests/test_demo.py': 'def test_ok():\n    assert True\n'}
    implementation = PytestImplementation(
        source=package_from_files(files),
        python_version='3.14',
        main_file='tests/test_demo.py',
        inputs=('base_url',),
    )
    return implementation, files


def _results_run_view(
    run_id: str = 'run-1',
    task_id: str = 'task-1',
) -> RunView:
    return RunView(
        run_id=run_id,
        task_id=task_id,
        task_name='任务一',
        project_version='v1',
        received_at='2026-01-01T00:00:00.000Z',
        counts={'passed': 1, 'failed': 1},
        results=(
            RevisionResultView(
                position=1,
                testpoint_id='testpoint-1',
                revision_ver=1,
                testpoint_name='测试点一',
                status='passed',
                output='ok',
                duration_ms=12.5,
            ),
            RevisionResultView(
                position=2,
                testpoint_id='testpoint-2',
                revision_ver=3,
                testpoint_name='测试点二',
                status='failed',
                output='boom',
                duration_ms=3.0,
            ),
        ),
    )


class AccessProjectContextReaderTest(unittest.TestCase):
    def test_get_project_maps_view_and_passes_command(self) -> None:
        calls: list[GetProject] = []

        def read_project(command: GetProject) -> ProjectView:
            calls.append(command)
            return ProjectView(
                project_id=PROJECT_ID,
                name='Demo',
                web_config={'base_url': 'https://example.test'},
                created_at=NOW,
            )

        reader = AccessProjectContextReader(
            SimpleNamespace(get_project=read_project)
        )
        project = reader.get_project(PROJECT_ID)

        self.assertEqual(project, ProjectInfo(PROJECT_ID, 'Demo'))
        self.assertEqual(calls, [GetProject(project_id=PROJECT_ID)])

    def test_get_project_folds_access_error(self) -> None:
        def read_project(command: GetProject) -> ProjectView:
            raise ProjectNotFound(command.project_id)

        reader = AccessProjectContextReader(
            SimpleNamespace(get_project=read_project)
        )
        self.assertIsNone(reader.get_project(PROJECT_ID))

    def test_list_versions_returns_tuple(self) -> None:
        calls: list[ListProjectVersions] = []

        def read_versions(command: ListProjectVersions) -> list[str]:
            calls.append(command)
            return ['v1', 'v2']

        reader = AccessProjectContextReader(
            SimpleNamespace(list_project_versions=read_versions)
        )

        self.assertEqual(reader.list_versions(PROJECT_ID), ('v1', 'v2'))
        self.assertEqual(
            calls, [ListProjectVersions(project_id=PROJECT_ID)]
        )

    def test_list_versions_folds_access_error_to_empty_tuple(self) -> None:
        def read_versions(command: ListProjectVersions) -> list[str]:
            raise ProjectNotFound(command.project_id)

        reader = AccessProjectContextReader(
            SimpleNamespace(list_project_versions=read_versions)
        )
        self.assertEqual(reader.list_versions(PROJECT_ID), ())

    def test_get_version_docs_maps_documents(self) -> None:
        calls: list[GetProjectVersion] = []

        def read_version(command: GetProjectVersion) -> ProjectVersionView:
            calls.append(command)
            return ProjectVersionView(
                project_id=PROJECT_ID,
                proj_ver='v1',
                docs=(
                    DocumentView(
                        doc_id='doc-1',
                        name='需求',
                        kind='requirements',
                        text='需求原文',
                    ),
                    DocumentView(
                        doc_id='doc-2',
                        name='接口',
                        kind='openapi',
                        text='接口原文',
                    ),
                ),
                created_at=NOW,
            )

        reader = AccessProjectContextReader(
            SimpleNamespace(get_project_version=read_version)
        )
        docs = reader.get_version_docs(PROJECT_ID, 'v1')

        self.assertEqual(
            docs,
            (
                ProjectDocument(
                    doc_id='doc-1',
                    name='需求',
                    kind='requirements',
                    text='需求原文',
                ),
                ProjectDocument(
                    doc_id='doc-2',
                    name='接口',
                    kind='openapi',
                    text='接口原文',
                ),
            ),
        )
        self.assertEqual(
            calls,
            [GetProjectVersion(project_id=PROJECT_ID, proj_ver='v1')],
        )

    def test_list_version_docs_maps_summaries(self) -> None:
        calls: list[ListProjectVersionDocuments] = []

        def read_documents(
            command: ListProjectVersionDocuments,
        ) -> list[DocumentSummaryView]:
            calls.append(command)
            return [
                DocumentSummaryView(
                    doc_id='doc-1',
                    name='需求',
                    kind='requirements',
                    char_count=2,
                )
            ]

        reader = AccessProjectContextReader(
            SimpleNamespace(list_project_version_documents=read_documents)
        )
        result = reader.list_version_docs(PROJECT_ID, 'v1')

        self.assertEqual(
            result,
            (
                ProjectDocumentSummary(
                    doc_id='doc-1',
                    name='需求',
                    kind='requirements',
                    char_count=2,
                ),
            ),
        )
        self.assertEqual(
            calls,
            [
                ListProjectVersionDocuments(
                    project_id=PROJECT_ID, proj_ver='v1'
                )
            ],
        )

    def test_list_version_docs_folds_missing_version(self) -> None:
        def read_documents(command: ListProjectVersionDocuments):
            raise ProjectVersionNotFound(command.project_id, command.proj_ver)

        reader = AccessProjectContextReader(
            SimpleNamespace(list_project_version_documents=read_documents)
        )
        self.assertIsNone(reader.list_version_docs(PROJECT_ID, 'v1'))

    def test_get_version_doc_maps_document_and_errors(self) -> None:
        document = DocumentView(
            doc_id='doc-1', name='需求', kind='requirements', text='需求原文'
        )

        def read_document(
            command: GetProjectVersionDocument,
        ) -> DocumentView:
            if command.doc_id == 'missing':
                raise DocumentNotFound(
                    command.project_id, command.proj_ver, command.doc_id
                )
            return document

        reader = AccessProjectContextReader(
            SimpleNamespace(get_project_version_document=read_document)
        )
        self.assertEqual(
            reader.get_version_doc(PROJECT_ID, 'v1', 'doc-1'),
            DocumentLookupResult(
                version_exists=True,
                document=ProjectDocument(
                    doc_id='doc-1',
                    name='需求',
                    kind='requirements',
                    text='需求原文',
                ),
            ),
        )
        self.assertEqual(
            reader.get_version_doc(PROJECT_ID, 'v1', 'missing'),
            DocumentLookupResult(version_exists=True),
        )

        def missing_version(command: GetProjectVersionDocument):
            raise ProjectVersionNotFound(command.project_id, command.proj_ver)

        reader = AccessProjectContextReader(
            SimpleNamespace(get_project_version_document=missing_version)
        )
        self.assertEqual(
            reader.get_version_doc(PROJECT_ID, 'v1', 'doc-1'),
            DocumentLookupResult(version_exists=False),
        )

    def test_get_version_docs_folds_missing_project_or_version(self) -> None:
        for error in (
            ProjectNotFound(PROJECT_ID),
            ProjectVersionNotFound(PROJECT_ID, 'v1'),
        ):
            with self.subTest(error=type(error).__name__):
                reader = AccessProjectContextReader(
                    SimpleNamespace(
                        get_project_version=lambda command, exc=error: (
                            _raise(exc)
                        )
                    )
                )
                self.assertIsNone(reader.get_version_docs(PROJECT_ID, 'v1'))

    def test_unexpected_errors_are_not_swallowed(self) -> None:
        def read_project(command: GetProject) -> ProjectView:
            raise RuntimeError('database down')

        reader = AccessProjectContextReader(
            SimpleNamespace(get_project=read_project)
        )
        with self.assertRaises(RuntimeError):
            reader.get_project(PROJECT_ID)


class LibraryAgentReaderTest(unittest.TestCase):
    def _reader(self, **functions: object) -> LibraryAgentReader:
        library = SimpleNamespace(
            get_section_tree=_unexpected,
            get_testpoint_detail=_unexpected,
            get_testpoint_latest_revision=_unexpected,
            get_implementation_files=_unexpected,
        )
        for name, function in functions.items():
            setattr(library, name, function)
        return LibraryAgentReader(library)  # type: ignore[arg-type]

    def test_get_section_tree_maps_both_node_types(self) -> None:
        calls = []

        def read_tree(command: object) -> list[object]:
            calls.append(command)
            return [_section_view(), _testpoint_view()]

        reader = self._reader(get_section_tree=read_tree)
        nodes = reader.get_section_tree(PROJECT_ID, 'section-1')

        self.assertEqual(
            nodes,
            (
                SectionNode(
                    node_type='section',
                    node_id='section-1',
                    parent_id=None,
                    name='模块',
                ),
                SectionNode(
                    node_type='testpoint',
                    node_id='testpoint-1',
                    parent_id='section-1',
                    name='测试点',
                    latest_revision_ver=2,
                    latest_revision_status='draft',
                    latest_frozen_revision_ver=1,
                ),
            ),
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].project_id, PROJECT_ID)
        self.assertEqual(calls[0].section_id, 'section-1')

    def test_get_section_tree_folds_library_error(self) -> None:
        def read_tree(command: object) -> list[object]:
            raise NodeNotFound('section-1')

        reader = self._reader(get_section_tree=read_tree)
        self.assertIsNone(reader.get_section_tree(PROJECT_ID, 'section-1'))

    def test_get_section_tree_does_not_swallow_other_errors(self) -> None:
        def read_tree(command: object) -> list[object]:
            raise RuntimeError('database down')

        reader = self._reader(get_section_tree=read_tree)
        with self.assertRaises(RuntimeError):
            reader.get_section_tree(PROJECT_ID, None)

    def test_find_section_path_returns_names_from_root(self) -> None:
        section_a = _section_view(node_id='a', name='A', parent_id=None)
        section_b = _section_view(node_id='b', name='B', parent_id='a')
        tree = {
            None: [section_a],
            'a': [section_b, _testpoint_view(parent_id='a')],
            'b': [],
        }

        def read_tree(command: object) -> list[object]:
            return tree[command.section_id]

        reader = self._reader(get_section_tree=read_tree)

        self.assertEqual(reader.find_section_path(PROJECT_ID, 'a'), ('A',))
        self.assertEqual(
            reader.find_section_path(PROJECT_ID, 'b'), ('A', 'B')
        )

    def test_find_section_path_returns_none_for_testpoint_or_missing(
        self,
    ) -> None:
        section = _section_view()
        testpoint = _testpoint_view()
        tree = {None: [section, testpoint], 'section-1': []}

        def read_tree(command: object) -> list[object]:
            return tree[command.section_id]

        reader = self._reader(get_section_tree=read_tree)

        self.assertIsNone(
            reader.find_section_path(PROJECT_ID, 'testpoint-1')
        )
        self.assertIsNone(reader.find_section_path(PROJECT_ID, 'missing'))

    def test_find_section_path_folds_library_error(self) -> None:
        def read_tree(command: object) -> list[object]:
            raise LibraryError('boom')

        reader = self._reader(get_section_tree=read_tree)
        self.assertIsNone(reader.find_section_path(PROJECT_ID, 'a'))

    def test_find_section_path_survives_parent_child_cycle(self) -> None:
        section = _section_view(node_id='a', name='A')
        tree = {None: [section], 'a': [section]}

        def read_tree(command: object) -> list[object]:
            return tree[command.section_id]

        reader = self._reader(get_section_tree=read_tree)
        self.assertIsNone(reader.find_section_path(PROJECT_ID, 'missing'))

    def test_get_testpoint_latest_maps_detail(self) -> None:
        calls = []

        def read_latest(command: object) -> PointDetail:
            calls.append(command)
            return _detail_view()

        reader = self._reader(get_testpoint_latest_revision=read_latest)
        detail = reader.get_testpoint_latest(PROJECT_ID, 'testpoint-1')

        self.assertEqual(
            detail,
            RevisionDetail(
                testpoint_id='testpoint-1',
                project_id=PROJECT_ID,
                revision_ver=2,
                name='测试点',
                description='描述',
                implementation=None,
                proj_ver='v1',
                status='draft',
                testpoint_deleted=False,
            ),
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].testpoint_id, 'testpoint-1')

    def test_get_testpoint_latest_folds_error_and_other_project(self) -> None:
        def read_missing(command: object) -> PointDetail:
            raise NodeNotFound('testpoint-1')

        reader = self._reader(get_testpoint_latest_revision=read_missing)
        self.assertIsNone(
            reader.get_testpoint_latest(PROJECT_ID, 'testpoint-1')
        )

        other_project = _detail_view(project_id='project-2')
        reader = self._reader(
            get_testpoint_latest_revision=lambda command: other_project
        )
        self.assertIsNone(
            reader.get_testpoint_latest(PROJECT_ID, 'testpoint-1')
        )

    def test_get_testpoint_detail_maps_and_filters_project(self) -> None:
        calls = []

        def read_detail(command: object) -> PointDetail:
            calls.append(command)
            return _detail_view(revision_ver=command.revision_ver)

        reader = self._reader(get_testpoint_detail=read_detail)
        detail = reader.get_testpoint_detail(PROJECT_ID, 'testpoint-1', 2)

        self.assertEqual(detail.revision_ver, 2)
        self.assertEqual(calls[0].testpoint_id, 'testpoint-1')
        self.assertEqual(calls[0].revision_ver, 2)

        foreign = self._reader(
            get_testpoint_detail=lambda command: _detail_view(
                project_id='project-2'
            )
        )
        self.assertIsNone(
            foreign.get_testpoint_detail(PROJECT_ID, 'testpoint-1', 2)
        )

    def test_get_testpoint_detail_folds_library_error(self) -> None:
        def read_detail(command: object) -> PointDetail:
            raise RevisionNotFound('testpoint-1', 2)

        reader = self._reader(get_testpoint_detail=read_detail)
        self.assertIsNone(
            reader.get_testpoint_detail(PROJECT_ID, 'testpoint-1', 2)
        )

    def test_get_implementation_files_returns_dict(self) -> None:
        calls = []

        def read_files(command: object) -> dict[str, str]:
            calls.append(command)
            return {'tests/test_demo.py': 'def test_ok():\n    pass\n'}

        reader = self._reader(get_implementation_files=read_files)
        files = reader.get_implementation_files('testpoint-1', 2)

        self.assertEqual(
            files, {'tests/test_demo.py': 'def test_ok():\n    pass\n'}
        )
        self.assertEqual(calls[0].testpoint_id, 'testpoint-1')
        self.assertEqual(calls[0].revision_ver, 2)

    def test_get_implementation_files_folds_library_error(self) -> None:
        def read_files(command: object) -> dict[str, str]:
            raise ImplementationRequired('testpoint-1', 2)

        reader = self._reader(get_implementation_files=read_files)
        self.assertIsNone(reader.get_implementation_files('testpoint-1', 2))


class ResultsAgentRunReaderTest(unittest.TestCase):
    def _reader(
        self,
        get_task_detail: object,
        run: RunView | None = None,
        runs: list[ResultsRunSummary] | None = None,
        result_error: ResultError | None = None,
    ) -> ResultsAgentRunReader:
        calls: list[tuple[str, object]] = []

        def read_run(command: object) -> RunView:
            calls.append(('get_run', command))
            if result_error is not None:
                raise result_error
            assert run is not None
            return run

        def read_runs(command: object) -> list[ResultsRunSummary]:
            calls.append(('list_runs', command))
            if result_error is not None:
                raise result_error
            return runs or []

        reader = ResultsAgentRunReader(
            SimpleNamespace(get_run=read_run, list_runs=read_runs),
            get_task_detail,
        )
        reader.calls = calls
        return reader

    def test_get_run_maps_detail_and_passes_command(self) -> None:
        reader = self._reader(
            lambda task_id: SimpleNamespace(project_id=PROJECT_ID),
            run=_results_run_view(),
        )
        detail = reader.get_run(PROJECT_ID, 'run-1')

        self.assertEqual(
            detail,
            RunDetail(
                run_id='run-1',
                task_id='task-1',
                received_at='2026-01-01T00:00:00.000Z',
                counts={'passed': 1, 'failed': 1},
                results=(
                    RunResult(
                        testpoint_id='testpoint-1',
                        revision_ver=1,
                        status='passed',
                        output='ok',
                        duration_ms=12.5,
                    ),
                    RunResult(
                        testpoint_id='testpoint-2',
                        revision_ver=3,
                        status='failed',
                        output='boom',
                        duration_ms=3.0,
                    ),
                ),
            ),
        )
        self.assertEqual(reader.calls[0][0], 'get_run')
        self.assertEqual(reader.calls[0][1].run_id, 'run-1')

    def test_get_run_folds_result_error(self) -> None:
        reader = self._reader(
            lambda task_id: SimpleNamespace(project_id=PROJECT_ID),
            result_error=ResultError('no run'),
        )
        self.assertIsNone(reader.get_run(PROJECT_ID, 'run-1'))

    def test_get_run_returns_none_for_other_project_or_missing_task(
        self,
    ) -> None:
        foreign = self._reader(
            lambda task_id: SimpleNamespace(project_id='project-2'),
            run=_results_run_view(),
        )
        self.assertIsNone(foreign.get_run(PROJECT_ID, 'run-1'))

        missing = self._reader(lambda task_id: None, run=_results_run_view())
        self.assertIsNone(missing.get_run(PROJECT_ID, 'run-1'))

    def test_list_runs_filters_project_and_maps_summaries(self) -> None:
        runs = [
            ResultsRunSummary(
                run_id='run-1',
                task_id='task-1',
                task_name='任务一',
                project_version='v1',
                received_at='2026-01-01T00:00:00.000Z',
                counts={'passed': 1},
            ),
            ResultsRunSummary(
                run_id='run-2',
                task_id='task-2',
                task_name='任务二',
                project_version='v1',
                received_at='2026-01-01T00:00:00.000Z',
                counts={'failed': 1},
            ),
            ResultsRunSummary(
                run_id='run-3',
                task_id='task-1',
                task_name='任务一',
                project_version='v1',
                received_at=None,
                counts={},
            ),
        ]
        owners = {'task-1': PROJECT_ID, 'task-2': 'project-2'}
        reader = self._reader(
            lambda task_id: SimpleNamespace(project_id=owners[task_id]),
            runs=runs,
        )

        summaries = reader.list_runs(PROJECT_ID, task_id='task-1', limit=7)

        self.assertEqual(
            summaries,
            (
                RunSummary(
                    run_id='run-1',
                    task_id='task-1',
                    received_at='2026-01-01T00:00:00.000Z',
                    counts={'passed': 1},
                ),
                RunSummary(
                    run_id='run-3',
                    task_id='task-1',
                    received_at=None,
                    counts={},
                ),
            ),
        )
        command = reader.calls[0][1]
        self.assertEqual(command.task_id, 'task-1')
        self.assertEqual(command.limit, 7)

    def test_list_runs_folds_result_error(self) -> None:
        reader = self._reader(
            lambda task_id: SimpleNamespace(project_id=PROJECT_ID),
            result_error=ResultError('boom'),
        )
        self.assertEqual(reader.list_runs(PROJECT_ID), ())


class _FakeWriterLibrary:
    '''记录写命令；按需返回写模型或抛用例库业务错误。'''

    def __init__(
        self,
        error: LibraryError | None = None,
        *,
        section: SectionTreeNode | None = None,
        testpoint: PointTreeNode | None = None,
        detail: PointDetail | None = None,
    ) -> None:
        self.error = error
        self.section = section
        self.testpoint = testpoint
        self.detail = detail
        self.calls: list[tuple[str, object]] = []

    def _record(self, name: str, command: object) -> None:
        self.calls.append((name, command))
        if self.error is not None:
            raise self.error

    def create_section(self, command: object) -> SectionTreeNode:
        self._record('create_section', command)
        assert self.section is not None
        return self.section

    def add_testpoint(self, command: object) -> PointTreeNode:
        self._record('add_testpoint', command)
        assert self.testpoint is not None
        return self.testpoint

    def revise_testpoint(self, command: object) -> PointDetail:
        self._record('revise_testpoint', command)
        assert self.detail is not None
        return self.detail

    def set_implementation(self, command: object) -> PointDetail:
        self._record('set_implementation', command)
        assert self.detail is not None
        return self.detail


class LibraryWriterAdapterTest(unittest.TestCase):
    def test_create_section_returns_node_id(self) -> None:
        library = _FakeWriterLibrary(section=_section_view())
        writer = LibraryWriterAdapter(library)  # type: ignore[arg-type]

        result = writer.create_section(
            'actor-1', PROJECT_ID, 'parent-1', '模块'
        )

        self.assertEqual(result, {'node_id': 'section-1'})
        command = library.calls[0][1]
        self.assertEqual(command.actor_id, 'actor-1')
        self.assertEqual(command.project_id, PROJECT_ID)
        self.assertEqual(command.parent_id, 'parent-1')
        self.assertEqual(command.name, '模块')

    def test_add_testpoint_returns_ids(self) -> None:
        library = _FakeWriterLibrary(testpoint=_testpoint_view())
        writer = LibraryWriterAdapter(library)  # type: ignore[arg-type]

        result = writer.add_testpoint(
            'actor-1',
            PROJECT_ID,
            'section-1',
            '测试点',
            'v1',
            '描述',
        )

        self.assertEqual(
            result, {'testpoint_id': 'testpoint-1', 'revision_ver': 2}
        )
        command = library.calls[0][1]
        self.assertEqual(command.project_id, PROJECT_ID)
        self.assertEqual(command.section_id, 'section-1')
        self.assertEqual(command.name, '测试点')
        self.assertEqual(command.proj_ver, 'v1')
        self.assertEqual(command.description, '描述')

    def test_revise_testpoint_returns_ids(self) -> None:
        library = _FakeWriterLibrary(detail=_detail_view(revision_ver=3))
        writer = LibraryWriterAdapter(library)  # type: ignore[arg-type]

        result = writer.revise_testpoint(
            'actor-1', 'testpoint-1', 'v1', '新名称', '新描述'
        )

        self.assertEqual(
            result, {'testpoint_id': 'testpoint-1', 'revision_ver': 3}
        )
        command = library.calls[0][1]
        self.assertEqual(command.actor_id, 'actor-1')
        self.assertEqual(command.testpoint_id, 'testpoint-1')
        self.assertEqual(command.proj_ver, 'v1')
        self.assertEqual(command.revision_detail.name, '新名称')
        self.assertEqual(command.revision_detail.description, '新描述')

    def test_set_implementation_parses_declaration_and_returns_ids(
        self,
    ) -> None:
        implementation, files = _pytest_implementation()
        library = _FakeWriterLibrary(detail=_detail_view(revision_ver=1))
        writer = LibraryWriterAdapter(library)  # type: ignore[arg-type]

        result = writer.set_implementation(
            'actor-1', 'testpoint-1', 1, implementation.to_dict(), files
        )

        self.assertEqual(
            result, {'testpoint_id': 'testpoint-1', 'revision_ver': 1}
        )
        command = library.calls[0][1]
        self.assertIsInstance(command.implementation, PytestImplementation)
        self.assertEqual(command.implementation, implementation)
        self.assertEqual(command.files, files)

    def test_set_implementation_rejects_invalid_declaration(self) -> None:
        library = _FakeWriterLibrary(detail=_detail_view())
        writer = LibraryWriterAdapter(library)  # type: ignore[arg-type]

        with self.assertRaises(ToolFailure) as raised:
            writer.set_implementation(
                'actor-1', 'testpoint-1', 1, {'kind': 'pytest'}, {}
            )

        self.assertEqual(raised.exception.code, 'INVALID_IMPLEMENTATION')
        self.assertEqual(library.calls, [])

    def test_library_errors_are_folded_to_tool_failure(self) -> None:
        implementation, files = _pytest_implementation()
        cases = [
            (
                'create_section',
                NodeNotFound('section-1'),
                lambda writer: writer.create_section(
                    'actor-1', PROJECT_ID, None, '模块'
                ),
                'NODE_NOT_FOUND',
            ),
            (
                'add_testpoint',
                NodeDeleted('section-1'),
                lambda writer: writer.add_testpoint(
                    'actor-1', PROJECT_ID, 'section-1', '测试点', 'v1', ''
                ),
                'NODE_DELETED',
            ),
            (
                'revise_testpoint',
                RevisionFrozen('testpoint-1', 1),
                lambda writer: writer.revise_testpoint(
                    'actor-1', 'testpoint-1', 'v1', '名称', ''
                ),
                'REVISION_FROZEN',
            ),
            (
                'set_implementation',
                ImplementationRequired('testpoint-1', 1),
                lambda writer: writer.set_implementation(
                    'actor-1',
                    'testpoint-1',
                    1,
                    implementation.to_dict(),
                    files,
                ),
                'IMPLEMENTATION_REQUIRED',
            ),
        ]
        for name, error, call, expected_code in cases:
            with self.subTest(method=name):
                library = _FakeWriterLibrary(error=error)
                writer = LibraryWriterAdapter(library)  # type: ignore[arg-type]
                with self.assertRaises(ToolFailure) as raised:
                    call(writer)
                self.assertEqual(raised.exception.code, expected_code)
                self.assertEqual(raised.exception.message, error.message)


class TrialRunnerAdapterTest(unittest.TestCase):
    def test_success_maps_to_trial_outcome_and_passes_arguments(
        self,
    ) -> None:
        calls = []

        def exec_testcase(
            actor_id: str, testpoint_id: str, revision_ver: int
        ) -> RevisionOutcome:
            calls.append((actor_id, testpoint_id, revision_ver))
            return RevisionOutcome(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                status='passed',
                output='ok',
                duration_ms=12.5,
            )

        runner = TrialRunnerAdapter(exec_testcase)
        outcome = runner.run_trial('actor-1', 'testpoint-1', 2)

        self.assertEqual(
            outcome,
            TrialOutcome(status='passed', output='ok', duration_ms=12.5),
        )
        self.assertEqual(calls, [('actor-1', 'testpoint-1', 2)])

    def test_executor_errors_map_to_stable_codes(self) -> None:
        cases = [
            (ExecInvalidArgument('bad'), 'INVALID_ARGUMENT'),
            (ExecTaskNotFound('task-1'), 'TASK_NOT_FOUND'),
            (ExecRevisionNotFound('testpoint-1', 2), 'REVISION_NOT_FOUND'),
            (RevisionNotFrozen('testpoint-1', 2), 'REVISION_NOT_FROZEN'),
            (ImplementationMissing('testpoint-1', 2), 'IMPLEMENTATION_REQUIRED'),
            (BindingUnavailable('missing binding'), 'BINDING_UNAVAILABLE'),
            (PlatformNotSupported('pytest'), 'PLATFORM_NOT_SUPPORTED'),
            (EnvironmentBuildFailed('build failed'), 'ENVIRONMENT_BUILD_FAILED'),
            (SandboxBroken('broken'), 'SANDBOX_BROKEN'),
            (ExecutionTimeout('timeout'), 'EXECUTION_TIMEOUT'),
            (ExecError('unexpected'), 'EXECUTION_ERROR'),
            (TaskNotExecutable('task-1', 'DRAFT'), 'EXECUTION_ERROR'),
        ]
        for error, expected_code in cases:
            with self.subTest(error=type(error).__name__):

                def exec_testcase(
                    actor_id: str,
                    testpoint_id: str,
                    revision_ver: int,
                    exc: Exception = error,
                ) -> RevisionOutcome:
                    raise exc

                runner = TrialRunnerAdapter(exec_testcase)
                with self.assertRaises(ToolFailure) as raised:
                    runner.run_trial('actor-1', 'testpoint-1', 2)
                self.assertEqual(raised.exception.code, expected_code)
                self.assertEqual(raised.exception.message, str(error))

    def test_unexpected_errors_are_not_swallowed(self) -> None:
        def exec_testcase(
            actor_id: str, testpoint_id: str, revision_ver: int
        ) -> RevisionOutcome:
            raise RuntimeError('unexpected')

        runner = TrialRunnerAdapter(exec_testcase)
        with self.assertRaises(RuntimeError):
            runner.run_trial('actor-1', 'testpoint-1', 2)


class _AlwaysExists:
    def project_version_exists(self, project_id: str, proj_ver: str) -> bool:
        return True


class GetTestPointLatestRevisionTest(unittest.TestCase):
    '''用内存 sqlite 与 build_library_app 验证新增读操作。'''

    @classmethod
    def setUpClass(cls) -> None:
        library_orm.start_mappers()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.engine = get_engine('sqlite://')
        library_orm.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        session_factory = get_session_factory(self.engine)
        files = LocalFileStore(Path(self._tmp.name) / 'files')
        self.app = build_library_app(
            session_factory, _AlwaysExists(), files=files
        )

    def _new_testpoint(
        self, name: str = '测试点'
    ) -> tuple[str, PointTreeNode]:
        section = self.app.create_section(
            CreateSection(
                actor_id='actor-1',
                project_id=PROJECT_ID,
                parent_id=None,
                name='模块',
            )
        )
        testpoint = self.app.add_testpoint(
            AddTestPoint(
                actor_id='actor-1',
                project_id=PROJECT_ID,
                section_id=section.node_id,
                name=name,
                proj_ver='v1',
                description='描述',
            )
        )
        return section.node_id, testpoint

    def _latest(self, testpoint_id: str) -> PointDetail:
        return self.app.get_testpoint_latest_revision(
            GetTestPointLatestRevision(testpoint_id=testpoint_id)
        )

    def _freeze(self, testpoint_id: str) -> None:
        implementation, files = _pytest_implementation()
        self.app.set_implementation(
            SetImplementation(
                actor_id='actor-1',
                testpoint_id=testpoint_id,
                revision_ver=1,
                implementation=implementation,
                files=files,
            )
        )
        self.app.audit_and_freeze(
            AuditAndFreeze(
                actor_id='actor-1',
                testpoint_id=testpoint_id,
                revision_ver=1,
            )
        )

    def test_returns_latest_draft_revision(self) -> None:
        _, testpoint = self._new_testpoint()

        latest = self._latest(testpoint.node_id)

        self.assertEqual(latest.revision_ver, 1)
        self.assertEqual(latest.status, 'draft')
        self.assertEqual(latest.name, '测试点')
        self.assertEqual(latest.description, '描述')
        self.assertEqual(latest.project_id, PROJECT_ID)

        self.app.revise_testpoint(
            ReviseTestPoint(
                actor_id='actor-1',
                testpoint_id=testpoint.node_id,
                proj_ver='v1',
                revision_detail=LibraryRevisionDetail(
                    name='第二版', description='新描述'
                ),
            )
        )
        latest = self._latest(testpoint.node_id)
        self.assertEqual(latest.revision_ver, 2)
        self.assertEqual(latest.status, 'draft')
        self.assertEqual(latest.name, '第二版')

    def test_returns_frozen_and_reads_deleted_testpoint(self) -> None:
        _, testpoint = self._new_testpoint()
        self._freeze(testpoint.node_id)

        latest = self._latest(testpoint.node_id)
        self.assertEqual(latest.revision_ver, 1)
        self.assertEqual(latest.status, 'frozen')
        self.assertFalse(latest.testpoint_deleted)

        self.app.delete_node(
            DeleteNode(actor_id='actor-1', node_id=testpoint.node_id)
        )
        latest = self._latest(testpoint.node_id)
        self.assertEqual(latest.revision_ver, 1)
        self.assertTrue(latest.testpoint_deleted)

    def test_omitted_revision_still_reads_latest_frozen(self) -> None:
        _, testpoint = self._new_testpoint()

        with self.assertRaises(RevisionNotFound):
            self.app.get_testpoint_detail(
                GetTestPointDetail(testpoint_id=testpoint.node_id)
            )

        self.app.revise_testpoint(
            ReviseTestPoint(
                actor_id='actor-1',
                testpoint_id=testpoint.node_id,
                proj_ver='v1',
                revision_detail=LibraryRevisionDetail(name='第二版'),
            )
        )
        self._freeze(testpoint.node_id)

        frozen = self.app.get_testpoint_detail(
            GetTestPointDetail(testpoint_id=testpoint.node_id)
        )
        self.assertEqual((frozen.revision_ver, frozen.status), (1, 'frozen'))
        latest = self._latest(testpoint.node_id)
        self.assertEqual((latest.revision_ver, latest.status), (2, 'draft'))

    def test_section_and_missing_node_are_rejected(self) -> None:
        section_id, _ = self._new_testpoint()

        with self.assertRaises(NotATestPoint):
            self._latest(section_id)
        with self.assertRaises(NodeNotFound):
            self._latest('missing-testpoint')


if __name__ == '__main__':
    unittest.main()
