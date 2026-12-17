'''项目删除后的跨模块数据清理与单事务回滚测试。'''

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select
from stsd.access import CreateProject
from stsd.agent import store as agent_store
from stsd.bootstrap import bootstrap
from stsd.config import get_engine, get_session_factory
from stsd.executor import store as executor_store
from stsd.library.adapters import orm as library_orm
from stsd.library.adapters.files import LocalFileStore
from stsd.task.analysis.adapters import orm as analysis_orm
from stsd.task.planning.adapters import orm as planning_orm
from stsd.task.results.adapters import orm as results_orm

ACTOR = 'actor-1'


class ProjectPurgeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.engine = get_engine(f'sqlite:///{base / "purge.db"}')
        self.ctx = bootstrap(
            get_session_factory(self.engine),
            file_store=LocalFileStore(base / 'files'),
            work_root=base / 'exec',
        )
        project = self.ctx.access.create_project(
            CreateProject(
                actor_id=ACTOR,
                project_name='待删除项目',
                web_config={'environments': [], 'default_env_id': ''},
            )
        )
        self.project_id = project.project_id

    def tearDown(self) -> None:
        self.ctx.shutdown()
        self.engine.dispose()
        self._tmp.cleanup()

    def seed(self, project_id: str, suffix: str) -> dict[str, str]:
        now = datetime.now(UTC)
        ids = {
            'task': f'task-{suffix}',
            'run': f'run-{suffix}',
            'tp': f'tp-{suffix}',
            'section': f'section-{suffix}',
            'analysis': f'analysis-{suffix}',
            'session': f'session-{suffix}',
            'message': f'message-{suffix}',
            'operation': f'op-{suffix}',
            'queue': f'queue-{suffix}',
        }
        with self.engine.begin() as connection:
            connection.execute(
                analysis_orm.failure_analyses.insert().values(
                    analysis_id=ids['analysis'],
                    project_id=project_id,
                    run_id=ids['run'],
                    task_id=ids['task'],
                    testpoint_id=ids['tp'],
                    revision_ver=1,
                    status='draft',
                    created_by=ACTOR,
                    created_at=now,
                    updated_by=ACTOR,
                    updated_at=now,
                )
            )
            connection.execute(
                analysis_orm.run_analysis_reports.insert().values(
                    run_id=ids['run'],
                    project_id=project_id,
                    task_id=ids['task'],
                    content='report',
                    generated_by=ACTOR,
                    generated_at=now,
                )
            )
            connection.execute(
                planning_orm.tasks.insert().values(
                    task_id=ids['task'],
                    project_id=project_id,
                    project_version='v1',
                    title='任务',
                    status='DRAFT',
                    created_at=now,
                    updated_at=now,
                )
            )
            connection.execute(
                planning_orm.task_items.insert().values(
                    task_id=ids['task'],
                    testpoint_id=ids['tp'],
                    revision_ver=1,
                    name='用例',
                    seq=1,
                )
            )
            connection.execute(
                results_orm.runs.insert().values(
                    run_id=ids['run'],
                    task_id=ids['task'],
                    received_at=now,
                )
            )
            connection.execute(
                results_orm.run_results.insert().values(
                    run_id=ids['run'],
                    position=1,
                    testpoint_id=ids['tp'],
                    revision_ver=1,
                    testpoint_name='用例',
                    status='passed',
                    output='',
                    duration_ms=0.0,
                )
            )
            connection.execute(
                results_orm.run_result_evidence.insert().values(
                    run_id=ids['run'],
                    testpoint_id=ids['tp'],
                    revision_ver=1,
                )
            )
            connection.execute(
                agent_store.agent_sessions.insert().values(
                    session_id=ids['session'],
                    project_id=project_id,
                    actor_id=ACTOR,
                    title='会话',
                    status='idle',
                    created_at=now,
                    updated_at=now,
                )
            )
            connection.execute(
                agent_store.agent_messages.insert().values(
                    message_id=ids['message'],
                    session_id=ids['session'],
                    seq=1,
                    role='user',
                    content='配置环境',
                    created_at=now,
                )
            )
            connection.execute(
                agent_store.agent_operations.insert().values(
                    operation_id=ids['operation'],
                    session_id=ids['session'],
                    kind='upsert_project_environment',
                    status='pending',
                    payload='{}',
                    tool_call_id='call_1',
                    created_at=now,
                )
            )
            connection.execute(
                library_orm.lib_nodes.insert().values(
                    node_id=ids['section'],
                    kind='section',
                    project_id=project_id,
                    parent_id=None,
                    name='模块',
                    is_deleted=False,
                    created_at=now,
                    updated_at=now,
                    created_by=ACTOR,
                    updated_by=ACTOR,
                )
            )
            connection.execute(
                library_orm.lib_nodes.insert().values(
                    node_id=ids['tp'],
                    kind='testpoint',
                    project_id=project_id,
                    parent_id=ids['section'],
                    name=None,
                    is_deleted=False,
                    created_at=now,
                    updated_at=now,
                    created_by=ACTOR,
                    updated_by=ACTOR,
                )
            )
            connection.execute(
                library_orm.testpoint_revisions.insert().values(
                    testpoint_id=ids['tp'],
                    revision_ver=1,
                    name='用例',
                    description='',
                    proj_ver='v1',
                    status='draft',
                    created_at=now,
                    created_by=ACTOR,
                )
            )
            connection.execute(
                executor_store.exec_queue.insert().values(
                    task_run_id=ids['queue'],
                    task_id=ids['task'],
                    project_id=project_id,
                    status='pending',
                    created_by=ACTOR,
                    created_at=now,
                )
            )
        return ids

    def ids(self) -> dict[str, set[str]]:
        with self.engine.connect() as connection:
            return {
                'analysis': set(
                    connection.scalars(
                        select(analysis_orm.failure_analyses.c.analysis_id)
                    )
                ),
                'reports': set(
                    connection.scalars(
                        select(analysis_orm.run_analysis_reports.c.run_id)
                    )
                ),
                'tasks': set(
                    connection.scalars(select(planning_orm.tasks.c.task_id))
                ),
                'task_items': set(
                    connection.scalars(
                        select(planning_orm.task_items.c.testpoint_id)
                    )
                ),
                'runs': set(
                    connection.scalars(select(results_orm.runs.c.run_id))
                ),
                'run_results': set(
                    connection.scalars(
                        select(results_orm.run_results.c.testpoint_id)
                    )
                ),
                'evidence': set(
                    connection.scalars(
                        select(results_orm.run_result_evidence.c.testpoint_id)
                    )
                ),
                'sessions': set(
                    connection.scalars(
                        select(agent_store.agent_sessions.c.session_id)
                    )
                ),
                'messages': set(
                    connection.scalars(
                        select(agent_store.agent_messages.c.message_id)
                    )
                ),
                'operations': set(
                    connection.scalars(
                        select(agent_store.agent_operations.c.operation_id)
                    )
                ),
                'nodes': set(
                    connection.scalars(select(library_orm.lib_nodes.c.node_id))
                ),
                'revisions': set(
                    connection.scalars(
                        select(library_orm.testpoint_revisions.c.testpoint_id)
                    )
                ),
                'queue': set(
                    connection.scalars(
                        select(executor_store.exec_queue.c.task_run_id)
                    )
                ),
            }

    def test_purge_removes_all_module_rows_and_keeps_other_project(self) -> None:
        target = self.seed(self.project_id, 'target')
        other = self.seed('other-project', 'other')

        self.ctx.purge_project_data(self.project_id)

        remaining = self.ids()
        table_keys = {
            'analysis': ('analysis',),
            'reports': ('run',),
            'tasks': ('task',),
            'task_items': ('tp',),
            'runs': ('run',),
            'run_results': ('tp',),
            'evidence': ('tp',),
            'sessions': ('session',),
            'messages': ('message',),
            'operations': ('operation',),
            'nodes': ('section', 'tp'),
            'revisions': ('tp',),
            'queue': ('queue',),
        }
        for name, values in remaining.items():
            with self.subTest(table=name):
                target_values = {
                    target[key] for key in table_keys[name]
                }
                other_values = {
                    other[key] for key in table_keys[name]
                }
                self.assertTrue(
                    values.isdisjoint(target_values),
                    f'{name} still has target rows: {values & target_values}',
                )
                self.assertTrue(
                    other_values.issubset(values),
                    f'{name} lost other project rows: {other_values - values}',
                )

    def test_purge_rolls_back_entire_transaction_on_failure(self) -> None:
        target = self.seed(self.project_id, 'target')
        before = self.ids()
        with patch(
            'stsd.executor.store.purge_project',
            side_effect=RuntimeError('purge failed'),
        ), self.assertRaises(RuntimeError):
            self.ctx.purge_project_data(self.project_id)
        after = self.ids()
        self.assertEqual(after, before)
        self.assertIn(target['analysis'], after['analysis'])
        self.assertIn(target['task'], after['tasks'])
        self.assertIn(target['run'], after['runs'])
        self.assertIn(target['session'], after['sessions'])
        self.assertIn(target['tp'], after['nodes'])
        self.assertIn(target['queue'], after['queue'])


if __name__ == '__main__':
    unittest.main()
