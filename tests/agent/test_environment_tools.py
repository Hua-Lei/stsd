'''upsert_project_environment 的审批拦截、载荷脱敏与写端口调用测试。'''

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from typing import Any

from stsd.agent import (
    AgentDeps,
    AgentSettings,
    GetSession,
    OperationDecision,
    ResolveOperations,
    StartSession,
    build_agent_app,
    tools,
)
from stsd.agent import store as agent_store
from stsd.agent.errors import ToolFailure
from stsd.agent.store import AgentStore
from stsd.config import get_engine, get_session_factory

from tests.test_agent_service import (
    ACTOR,
    PROJECT_ID,
    FakeLibrary,
    FakeProjects,
    FakeRuns,
    FakeTasks,
    FakeWriter,
    ScriptedLLM,
    tool_call,
    tool_script,
)

SECRETS = (
    'real-var-secret',
    'real-hook-secret',
    'real-admin-token',
    'real-password',
    'real-client-secret',
)


def upsert_call() -> Any:
    arguments = {
        'env_id': 'staging',
        'name': '预发环境',
        'target_version': 'v2',
        'base_url': 'https://staging.example.test',
        'allow_trial': False,
        'is_default': True,
        'variables': {
            'API_TOKEN': 'real-var-secret',
            'PLAIN': 'plain',
        },
        'hooks': {
            'before_run': {
                'url': 'https://hooks.test/reset',
                'method': 'POST',
                'headers': {
                    'Authorization': 'Bearer real-hook-secret',
                    'X-Trace': 'trace',
                },
                'timeout': 5,
            }
        },
        'auth_profiles': {
            'admin': {
                'kind': 'bearer',
                'token': 'real-admin-token',
            },
            'member': {
                'kind': 'http_login',
                'login_url': '/auth/login',
                'headers': {'X-Client-Secret': 'real-client-secret'},
                'body': {
                    'username': 'alice',
                    'password': 'real-password',
                },
                'token_path': 'data.token',
            },
        },
    }
    return tool_call(
        'call_env', 'upsert_project_environment', json.dumps(arguments)
    )


class FakeEnvironmentWriter:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.error: Exception | None = None
        self.result: dict[str, Any] = {
            'id': 'staging',
            'name': '预发环境',
            'target_version': 'v2',
            'base_url': 'https://staging.example.test',
            'allow_trial': False,
            'variables': {
                'API_TOKEN': {'value': None, 'is_set': False, 'hint': ''},
                'PLAIN': 'plain',
            },
            'hooks': {},
            'auth_profiles': {
                'admin': {
                    'kind': 'bearer',
                    'token': {'value': None, 'is_set': False, 'hint': ''},
                },
                'member': {
                    'kind': 'http_login',
                    'body': {
                        'password': {
                            'value': None,
                            'is_set': False,
                            'hint': '',
                        }
                    },
                },
            },
            'unconfigured_secrets': [
                'variables.API_TOKEN',
                'auth_profiles.admin.token',
                'auth_profiles.member.body.password',
            ],
        }

    def upsert_environment(
        self,
        actor_id: str,
        project_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                'actor_id': actor_id,
                'project_id': project_id,
                'kwargs': kwargs,
            }
        )
        if self.error is not None:
            raise self.error
        return dict(self.result)


class EnvironmentToolTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "agent.db"}'
        )
        self.engine = engine
        agent_store.metadata.create_all(engine)
        session_factory = get_session_factory(engine)
        self.store = AgentStore(session_factory)
        self.projects = FakeProjects()
        self.library = FakeLibrary()
        self.runs = FakeRuns()
        self.writer = FakeWriter()
        self.tasks = FakeTasks()
        self.environment_writer = FakeEnvironmentWriter()
        self.llm = ScriptedLLM()
        deps = AgentDeps(
            projects=self.projects,
            library=self.library,
            runs=self.runs,
            writer=self.writer,
            tasks=self.tasks,
            llm=self.llm,
            settings=AgentSettings(),
            environment_writer=self.environment_writer,
        )
        self.app = build_agent_app(session_factory, deps)

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def start_awaiting(self) -> Any:
        self.llm.add(tool_script(upsert_call()))
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=ACTOR,
                project_id=PROJECT_ID,
                prompt='根据接口文档配置测试环境',
                references=(),
            )
        )
        return turn.session_id, list(turn.events)

    def session_view(self, session_id: str):
        return self.app.get_session(
            GetSession(actor_id=ACTOR, session_id=session_id)
        )

    def resolve(self, session_id: str, operation_id: str):
        return self.app.resolve_operations(
            ResolveOperations(
                actor_id=ACTOR,
                session_id=session_id,
                decisions=[OperationDecision(operation_id, 'approve')],
            )
        )

    def test_spec_requires_approval_and_prepare_normalizes_fields(self) -> None:
        spec = tools.find_tool('upsert_project_environment')
        self.assertIsNotNone(spec)
        assert spec is not None
        self.assertTrue(spec.requires_approval)
        schema = dict(spec.parameters_schema)
        self.assertEqual(
            set(schema['properties']),
            {
                'env_id',
                'name',
                'target_version',
                'base_url',
                'allow_trial',
                'is_default',
                'variables',
                'hooks',
                'auth_profiles',
            },
        )
        prepared = tools.prepare_write_arguments(
            'upsert_project_environment',
            {
                'env_id': '  staging  ',
                'name': ' 预发环境 ',
                'allow_trial': False,
                'is_default': True,
                'variables': {'PLAIN': 'p'},
                'hooks': {'before_run': {'url': 'https://hooks.test/x'}},
                'auth_profiles': {
                    'admin': {'kind': 'bearer', 'token': ''}
                },
            },
        )
        self.assertEqual(prepared['env_id'], 'staging')
        self.assertEqual(prepared['name'], '预发环境')
        self.assertFalse(prepared['allow_trial'])
        self.assertTrue(prepared['is_default'])
        self.assertEqual(prepared['variables'], {'PLAIN': 'p'})
        self.assertEqual(
            prepared['auth_profiles']['admin'],
            {'kind': 'bearer', 'token': ''},
        )
        self.assertNotIn('base_url', prepared)

        self.assertEqual(
            tools.prepare_write_arguments(
                'upsert_project_environment', {'env_id': '  '}
            ),
            {},
        )
        invalid = [
            {'env_id': 1},
            {'name': 1},
            {'allow_trial': 'yes'},
            {'variables': []},
            {'hooks': 'bad'},
            {'auth_profiles': []},
            {'auth_profiles': {'admin': 'bad'}},
            {'auth_profiles': {'': {'kind': 'bearer'}}},
        ]
        for args in invalid:
            with self.subTest(args=args), self.assertRaises(
                tools.ToolArgumentError
            ):
                tools.prepare_write_arguments(
                    'upsert_project_environment', args
                )

    def test_sanitizer_removes_plaintext_but_keeps_skeleton_markers(self) -> None:
        sanitized = tools.sanitize_environment_write_payload(
            {
                'variables': {
                    'API_TOKEN': 'secret',
                    'EMPTY_SECRET': '',
                    'PLAIN': 'ok',
                },
                'hooks': {
                    'before_run': {
                        'headers': {
                            'Authorization': 'Bearer secret',
                            'X-Trace': 'trace',
                        }
                    }
                },
                'auth_profiles': {
                    'admin': {'kind': 'bearer', 'token': 'secret'},
                    'member': {
                        'kind': 'http_login',
                        'headers': {'X-Client-Secret': 'secret'},
                        'body': {
                            'username': 'alice',
                            'password': 'secret',
                            'nested': [
                                {'api_key': 'secret', 'plain': 'ok'}
                            ],
                        },
                    },
                },
            }
        )
        self.assertEqual(sanitized['variables']['API_TOKEN'], None)
        self.assertEqual(sanitized['variables']['EMPTY_SECRET'], '')
        self.assertEqual(sanitized['variables']['PLAIN'], 'ok')
        self.assertEqual(
            sanitized['hooks']['before_run']['headers']['Authorization'],
            None,
        )
        self.assertEqual(
            sanitized['hooks']['before_run']['headers']['X-Trace'], 'trace'
        )
        self.assertEqual(
            sanitized['auth_profiles']['admin']['token'], None
        )
        member = sanitized['auth_profiles']['member']
        self.assertEqual(member['headers']['X-Client-Secret'], None)
        self.assertEqual(member['body']['password'], None)
        self.assertEqual(
            member['body']['nested'][0]['api_key'], None
        )
        self.assertEqual(member['body']['nested'][0]['plain'], 'ok')
        self.assertNotIn('secret', json.dumps(sanitized))

    def test_upsert_is_intercepted_sanitized_and_approved(self) -> None:
        session_id, _events = self.start_awaiting()
        operation = self.store.get_operation(
            self.session_view(session_id).operations[0].operation_id
        )
        assert operation is not None
        self.assertEqual(operation.kind, 'upsert_project_environment')
        self.assertEqual(operation.status, 'pending')
        self.assertEqual(self.environment_writer.calls, [])
        payload_text = json.dumps(dict(operation.payload), ensure_ascii=False)
        for secret in SECRETS:
            self.assertNotIn(secret, payload_text)
        self.assertIsNone(
            operation.payload['auth_profiles']['admin']['token']
        )
        self.assertIsNone(
            operation.payload['auth_profiles']['member']['body']['password']
        )
        self.assertIsNone(
            operation.payload['variables']['API_TOKEN']
        )
        self.assertEqual(
            operation.payload['variables']['PLAIN'], 'plain'
        )
        self.assertEqual(
            operation.payload['auth_profiles']['member']['body'][
                'username'
            ],
            'alice',
        )

        self.llm.add({'text': '已提交环境配置审批。', 'deltas': ['已提交']})
        view = self.resolve(session_id, operation.operation_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual(len(self.environment_writer.calls), 1)
        call = self.environment_writer.calls[0]
        self.assertEqual(call['actor_id'], ACTOR)
        self.assertEqual(call['project_id'], PROJECT_ID)
        kwargs = call['kwargs']
        self.assertEqual(kwargs['env_id'], 'staging')
        self.assertEqual(kwargs['name'], '预发环境')
        self.assertEqual(kwargs['target_version'], 'v2')
        self.assertEqual(kwargs['base_url'], 'https://staging.example.test')
        self.assertFalse(kwargs['allow_trial'])
        self.assertTrue(kwargs['is_default'])
        self.assertIsNone(kwargs['auth_profiles']['admin']['token'])
        self.assertIsNone(
            kwargs['variables']['API_TOKEN']
        )
        approved = view.operations[0]
        self.assertEqual(approved.status, 'approved')
        self.assertEqual(
            approved.result['unconfigured_secrets'],
            self.environment_writer.result['unconfigured_secrets'],
        )
        tool_messages = [
            message for message in view.messages if message.role == 'tool'
        ]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn('unconfigured_secrets', tool_messages[0].content)
        operation_text = json.dumps(
            asdict(approved), ensure_ascii=False
        ) + json.dumps(
            [
                message.content
                for message in view.messages
                if message.role == 'tool'
            ],
            ensure_ascii=False,
        )
        for secret in SECRETS:
            self.assertNotIn(secret, operation_text)

    def test_writer_failure_discards_operation_with_error(self) -> None:
        self.environment_writer.error = ToolFailure(
            'ENVIRONMENT_NOT_FOUND', '环境不存在'
        )
        session_id, _ = self.start_awaiting()
        operation = self.session_view(session_id).operations[0]
        self.llm.add({'text': '写入失败。', 'deltas': ['写入失败']})
        view = self.resolve(session_id, operation.operation_id)
        self.assertEqual(view.status, 'idle')
        failed = view.operations[0]
        self.assertEqual(failed.status, 'discarded')
        self.assertEqual(failed.error_code, 'ENVIRONMENT_NOT_FOUND')
        self.assertEqual(failed.error_message, '环境不存在')


if __name__ == '__main__':
    unittest.main()
