'''Agent HTTP 入口的测试。

服务层被替换成 Fake 门面，覆盖入口层自己负责的部分：SSE 帧的翻译与顺序、
读模型直传、操作者依赖，以及 AgentError 到 HTTP 状态码的映射。
'''

from __future__ import annotations

import json
import os
import tempfile
import unittest
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from stsd.agent.command import (
    CancelSession,
    Chat,
    GetSession,
    ListSessions,
    OperationDecision,
    ResolveOperations,
    StartSession,
)
from stsd.agent.errors import (
    InvalidArgument,
    LLMProviderError,
    OperationNotPending,
    ProjectNotFound,
    SessionBusy,
    SessionNotFound,
)
from stsd.agent.events import (
    MessageDelta,
    OperationCreated,
    SessionStarted,
    ThinkingDelta,
    ToolCallNotice,
    TurnDone,
    TurnFailed,
)
from stsd.agent.state import ContextReference
from stsd.agent.views import (
    MessageView,
    OperationView,
    SessionSummary,
    SessionView,
)
from stsd.api import create_app
from stsd.config import get_engine
from stsd.library.adapters.files import LocalFileStore
from tests.auth_helpers import issue_headers

CREATED_AT = '2026-12-02T10:00:00.000Z'
SSE_PATH = '/api/projects/proj_1/agent/sessions'
CHAT_PATH = '/api/agent/sessions/ses_1/chat'
DECISIONS_PATH = '/api/agent/sessions/ses_1/decisions'


def operation_view(*, status: str = 'pending') -> OperationView:
    return OperationView(
        operation_id='op_1',
        session_id='ses_1',
        kind='add_testpoint',
        status=status,
        payload={
            'section_id': 'sec_1',
            'proj_ver': 'v0.1',
            'name': '登录成功返回令牌',
            'description': '登录后返回合法令牌',
        },
        created_at=CREATED_AT,
        result={'testpoint_id': 'tp_9'} if status == 'approved' else None,
    )


def session_view(
    *, status: str = 'awaiting_op', operation_status: str = 'pending'
) -> SessionView:
    return SessionView(
        session_id='ses_1',
        project_id='proj_1',
        actor_id='actor-1',
        title='为登录接口规划测试点',
        status=status,
        messages=(
            MessageView(
                message_id='msg_1',
                role='user',
                content='为登录接口规划测试点',
                created_at=CREATED_AT,
            ),
        ),
        operations=(operation_view(status=operation_status),),
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )


class FakeAgent:
    '''按脚本返回读模型与流事件，并记录收到的命令。'''

    def __init__(self) -> None:
        self.calls: dict[str, list[object]] = {}
        self.failure: Exception | None = None
        self.start_events: Iterable[object] = ()
        self.chat_events: Iterable[object] = ()
        self.resolve_events: Iterable[object] = ()
        self.session = session_view()
        self.summaries: list[SessionSummary] = []

    def _record(self, name: str, command: object) -> None:
        self.calls.setdefault(name, []).append(command)
        if self.failure is not None:
            raise self.failure

    def start_session_stream(self, command: StartSession) -> object:
        self._record('start_session_stream', command)
        return SimpleNamespace(
            session_id='ses_1',
            project_id=command.project_id,
            events=iter(self.start_events),
        )

    def chat_stream(self, command: Chat) -> object:
        self._record('chat_stream', command)
        return SimpleNamespace(
            session_id=command.session_id,
            project_id='proj_1',
            events=iter(self.chat_events),
        )

    def get_session(self, command: GetSession) -> SessionView:
        self._record('get_session', command)
        return self.session

    def cancel_session(self, command: CancelSession) -> SessionView:
        self._record('cancel_session', command)
        return self.session

    def list_sessions(self, command: ListSessions) -> list[SessionSummary]:
        self._record('list_sessions', command)
        return list(self.summaries)

    def resolve_operations_stream(
        self, command: ResolveOperations
    ) -> object:
        self._record('resolve_operations_stream', command)
        return SimpleNamespace(
            session_id=command.session_id,
            project_id='proj_1',
            events=iter(self.resolve_events),
        )

    def session_project_id(self, command: object) -> str | None:
        session_id = getattr(command, 'session_id', '')
        return 'proj_1' if session_id == 'ses_1' else None


class FakeAccess:
    '''只提供入口层成员校验需要的项目成员查询。'''

    def __init__(self) -> None:
        self.members = {'proj_1': {'actor-1'}}

    def get_project_members(self, command: object) -> list[object]:
        from stsd.access import ProjectNotFound

        project_id = getattr(command, 'project_id', '')
        if project_id not in self.members:
            raise ProjectNotFound(project_id)
        return [
            SimpleNamespace(user_id=user_id)
            for user_id in self.members[project_id]
        ]


class AgentApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                'STSD_WORK_ROOT': str(base / 'exec'),
                'STSD_RUNTIME': 'local',
            },
        )
        self._env.start()
        self.engine = get_engine(f'sqlite:///{base / "agent.db"}')
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / 'files'),
            start_worker=False,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.fake = FakeAgent()
        original = self.app.state.context
        self.app.state.context = SimpleNamespace(
            agent=self.fake,
            auth=original.auth,
            access=FakeAccess(),
            shutdown=lambda: None,
        )
        self.headers = issue_headers(self.app, 'actor-1')

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def frames(self, response) -> list[tuple[str, dict]]:
        '''把响应体拆成 ``(事件名, data)`` 列表，并校验帧的两行形状。'''

        self.assertTrue(response.text.endswith('\n\n'), response.text)
        result: list[tuple[str, dict]] = []
        for block in response.text.split('\n\n')[:-1]:
            lines = block.split('\n')
            self.assertEqual(len(lines), 2, block)
            self.assertTrue(lines[0].startswith('event: '), block)
            self.assertTrue(lines[1].startswith('data: '), block)
            result.append(
                (
                    lines[0][len('event: '):],
                    json.loads(lines[1][len('data: '):]),
                )
            )
        return result

    def assert_sse_headers(self, response) -> None:
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.headers['content-type'],
            'text/event-stream; charset=utf-8',
        )
        self.assertEqual(response.headers['cache-control'], 'no-cache')
        self.assertEqual(response.headers['x-accel-buffering'], 'no')

    # ------------------------------------------------------------------
    # SSE
    # ------------------------------------------------------------------
    def test_start_session_stream_frames(self) -> None:
        self.fake.start_events = [
            SessionStarted(
                session_id='ses_1', project_id='proj_1', status='running'
            ),
            MessageDelta(delta='根据 v0.1 接口文档，'),
            MessageDelta(delta='我为您规划了测试点。'),
            TurnDone(
                session_id='ses_1', status='idle', pending_operation_ids=()
            ),
        ]
        response = self.client.post(
            SSE_PATH,
            headers=self.headers,
            json={
                'prompt': '为登录接口规划测试点',
                'references': [
                    {
                        'kind': 'testpoint_revision',
                        'target_id': 'tp_1',
                        'revision_ver': 2,
                    }
                ],
            },
        )
        self.assert_sse_headers(response)
        self.assertIn('根据 v0.1 接口文档', response.text)

        frames = self.frames(response)
        self.assertEqual(
            [name for name, _ in frames],
            [
                'session_started',
                'message_delta',
                'message_delta',
                'done',
            ],
        )
        self.assertEqual(
            frames[0][1],
            {
                'session_id': 'ses_1',
                'project_id': 'proj_1',
                'status': 'running',
            },
        )
        self.assertEqual(frames[1][1], {'delta': '根据 v0.1 接口文档，'})
        self.assertEqual(
            frames[3][1],
            {
                'session_id': 'ses_1',
                'status': 'idle',
                'pending_operation_ids': [],
            },
        )

        command = self.fake.calls['start_session_stream'][0]
        self.assertEqual(
            command,
            StartSession(
                actor_id='actor-1',
                project_id='proj_1',
                prompt='为登录接口规划测试点',
                references=[
                    ContextReference(
                        kind='testpoint_revision',
                        target_id='tp_1',
                        revision_ver=2,
                    )
                ],
            ),
        )

    def test_chat_stream_frames(self) -> None:
        operation = operation_view()
        self.fake.chat_events = [
            SessionStarted(
                session_id='ses_1', project_id='proj_1', status='running'
            ),
            ThinkingDelta(delta='先检查登录接口的参数定义'),
            ToolCallNotice(
                tool_call_id='call_1',
                name='get_version_docs',
                arguments={'proj_ver': 'v0.1'},
            ),
            OperationCreated(operation=operation),
            TurnDone(
                session_id='ses_1',
                status='awaiting_op',
                pending_operation_ids=('op_1',),
            ),
        ]
        response = self.client.post(
            CHAT_PATH,
            headers=self.headers,
            json={'prompt': '新增一条测试点'},
        )
        self.assert_sse_headers(response)

        frames = self.frames(response)
        self.assertEqual(
            [name for name, _ in frames],
            [
                'session_started',
                'thinking_delta',
                'tool_call',
                'operation_created',
                'done',
            ],
        )
        self.assertEqual(
            frames[1][1], {'delta': '先检查登录接口的参数定义'}
        )
        self.assertEqual(
            frames[2][1],
            {
                'tool_call_id': 'call_1',
                'name': 'get_version_docs',
                'arguments': {'proj_ver': 'v0.1'},
            },
        )
        self.assertEqual(frames[3][1], asdict(operation))
        self.assertEqual(
            frames[4][1],
            {
                'session_id': 'ses_1',
                'status': 'awaiting_op',
                'pending_operation_ids': ['op_1'],
            },
        )
        self.assertEqual(
            self.fake.calls['chat_stream'][0],
            Chat(
                actor_id='actor-1',
                session_id='ses_1',
                prompt='新增一条测试点',
                references=[],
            ),
        )

    def test_stream_error_frame(self) -> None:
        self.fake.chat_events = [
            SessionStarted(
                session_id='ses_1', project_id='proj_1', status='running'
            ),
            TurnFailed(
                code='LLM_PROVIDER_ERROR',
                message='upstream model request timed out',
            ),
        ]
        response = self.client.post(
            CHAT_PATH,
            headers=self.headers,
            json={'prompt': '继续'},
        )
        self.assert_sse_headers(response)

        frames = self.frames(response)
        self.assertEqual(
            [name for name, _ in frames], ['session_started', 'error']
        )
        self.assertEqual(
            frames[1][1],
            {
                'error': {
                    'code': 'LLM_PROVIDER_ERROR',
                    'message': 'upstream model request timed out',
                }
            },
        )

    def test_stream_crash_emits_internal_error_frame(self) -> None:
        def broken() -> Iterable[object]:
            yield SessionStarted(
                session_id='ses_1', project_id='proj_1', status='running'
            )
            raise RuntimeError('boom')

        self.fake.chat_events = broken()
        response = self.client.post(
            CHAT_PATH,
            headers=self.headers,
            json={'prompt': '继续'},
        )
        self.assert_sse_headers(response)

        frames = self.frames(response)
        self.assertEqual(
            [name for name, _ in frames], ['session_started', 'error']
        )
        self.assertEqual(
            frames[1][1],
            {
                'error': {
                    'code': 'INTERNAL_ERROR',
                    'message': 'internal server error',
                }
            },
        )

    # ------------------------------------------------------------------
    # 读接口与审批
    # ------------------------------------------------------------------
    def test_session_reads_and_operation_decisions(self) -> None:
        self.fake.session = session_view()
        self.fake.summaries = [
            SessionSummary(
                session_id='ses_1',
                project_id='proj_1',
                title='为登录接口规划测试点',
                status='awaiting_op',
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        ]

        response = self.client.get(
            '/api/agent/sessions/ses_1', headers=self.headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['session_id'], 'ses_1')
        self.assertEqual(body['title'], '为登录接口规划测试点')
        self.assertEqual(body['messages'][0]['role'], 'user')
        self.assertEqual(body['operations'][0]['operation_id'], 'op_1')
        self.assertEqual(
            self.fake.calls['get_session'][-1],
            GetSession(actor_id='actor-1', session_id='ses_1'),
        )

        response = self.client.get(SSE_PATH, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        listed = response.json()
        self.assertEqual(listed[0]['session_id'], 'ses_1')
        self.assertEqual(listed[0]['status'], 'awaiting_op')
        self.assertEqual(
            self.fake.calls['list_sessions'][-1],
            ListSessions(actor_id='actor-1', project_id='proj_1'),
        )

        self.fake.resolve_events = [
            SessionStarted(
                session_id='ses_1', project_id='proj_1', status='running'
            ),
            TurnDone(
                session_id='ses_1', status='idle', pending_operation_ids=()
            ),
        ]
        response = self.client.post(
            DECISIONS_PATH,
            headers=self.headers,
            json={
                'decisions': [
                    {'operation_id': 'op_1', 'action': 'approve'},
                ]
            },
        )
        self.assert_sse_headers(response)
        self.assertEqual(
            [name for name, _ in self.frames(response)],
            ['session_started', 'done'],
        )
        self.assertEqual(
            self.fake.calls['resolve_operations_stream'][-1],
            ResolveOperations(
                actor_id='actor-1',
                session_id='ses_1',
                decisions=[OperationDecision('op_1', 'approve')],
            ),
        )

        response = self.client.post(
            DECISIONS_PATH,
            headers=self.headers,
            json={
                'decisions': [
                    {'operation_id': 'op_1', 'action': 'discard'},
                ]
            },
        )
        self.assert_sse_headers(response)
        self.assertEqual(
            self.fake.calls['resolve_operations_stream'][-1],
            ResolveOperations(
                actor_id='actor-1',
                session_id='ses_1',
                decisions=[OperationDecision('op_1', 'discard')],
            ),
        )

    # ------------------------------------------------------------------
    # 错误
    # ------------------------------------------------------------------
    def test_missing_actor_is_rejected(self) -> None:
        response = self.client.post(
            DECISIONS_PATH,
            json={
                'decisions': [
                    {'operation_id': 'op_1', 'action': 'approve'}
                ]
            },
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json(),
            {
                'error': {
                    'code': 'UNAUTHORIZED',
                    'message': 'missing or invalid Authorization header',
                }
            },
        )
        self.assertEqual(self.fake.calls, {})

        response = self.client.get(SSE_PATH)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()['error']['code'], 'UNAUTHORIZED'
        )

    def test_agent_error_mapping(self) -> None:
        cases = [
            (
                'post',
                CHAT_PATH,
                {'prompt': '继续'},
                SessionBusy('ses_1'),
                409,
                'SESSION_BUSY',
            ),
            (
                'post',
                DECISIONS_PATH,
                {
                    'decisions': [
                        {'operation_id': 'op_1', 'action': 'approve'},
                    ]
                },
                OperationNotPending('op_1'),
                409,
                'OPERATION_NOT_PENDING',
            ),
            (
                'get',
                '/api/agent/sessions/missing',
                None,
                SessionNotFound('missing'),
                404,
                'SESSION_NOT_FOUND',
            ),
            (
                'post',
                '/api/projects/missing/agent/sessions',
                {'prompt': '你好'},
                ProjectNotFound('missing'),
                404,
                'PROJECT_NOT_FOUND',
            ),
            (
                'post',
                SSE_PATH,
                {'prompt': '你好'},
                InvalidArgument('prompt must not be empty'),
                422,
                'INVALID_ARGUMENT',
            ),
            (
                'post',
                CHAT_PATH,
                {'prompt': '继续'},
                LLMProviderError('upstream unavailable'),
                500,
                'LLM_PROVIDER_ERROR',
            ),
        ]
        for method, path, payload, error, status, code in cases:
            with self.subTest(code=code):
                self.fake.failure = error
                if method == 'get':
                    response = self.client.get(path, headers=self.headers)
                elif payload is None:
                    response = self.client.post(path, headers=self.headers)
                else:
                    response = self.client.post(
                        path, headers=self.headers, json=payload
                    )
                self.assertEqual(response.status_code, status, response.text)
                body = response.json()
                self.assertEqual(body['error']['code'], code)
                self.assertEqual(body['error']['message'], error.message)

    def test_reference_shape_errors(self) -> None:
        missing_revision = self.client.post(
            SSE_PATH,
            headers=self.headers,
            json={
                'prompt': '为修订生成实现',
                'references': [
                    {'kind': 'testpoint_revision', 'target_id': 'tp_1'}
                ],
            },
        )
        self.assertEqual(missing_revision.status_code, 422)
        self.assertEqual(
            missing_revision.json()['error']['code'], 'INVALID_ARGUMENT'
        )
        self.assertEqual(self.fake.calls, {})

        unknown_kind = self.client.post(
            SSE_PATH,
            headers=self.headers,
            json={
                'prompt': '你好',
                'references': [{'kind': 'unknown', 'target_id': 'x'}],
            },
        )
        self.assertEqual(unknown_kind.status_code, 422)
        self.assertEqual(
            unknown_kind.json()['error']['code'], 'INVALID_ARGUMENT'
        )

        extra_field = self.client.post(
            CHAT_PATH,
            headers=self.headers,
            json={
                'prompt': '你好',
                'references': [
                    {'kind': 'section', 'target_id': 'sec_1', 'typo': 1}
                ],
            },
        )
        self.assertEqual(extra_field.status_code, 422)
        self.assertEqual(
            extra_field.json()['error']['code'], 'INVALID_ARGUMENT'
        )

    def test_cancel_session_endpoint(self) -> None:
        self.fake.session = session_view(status='idle')
        response = self.client.post(
            '/api/agent/sessions/ses_1/cancel', headers=self.headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'idle')
        self.assertEqual(
            self.fake.calls['cancel_session'],
            [CancelSession(actor_id='actor-1', session_id='ses_1')],
        )

    def test_stream_async_emits_keepalive(self) -> None:
        import asyncio
        import time

        from stsd.api.routers.agent import SSE_KEEPALIVE_FRAME, _stream_async

        def slow_events():
            time.sleep(0.08)
            yield SessionStarted(
                session_id='ses_1', project_id='proj_1', status='running'
            )

        async def collect() -> list[str]:
            return [
                frame
                async for frame in _stream_async(
                    slow_events(), keepalive_seconds=0.02
                )
            ]

        frames = asyncio.run(collect())
        self.assertIn(SSE_KEEPALIVE_FRAME, frames)
        self.assertTrue(any('event: session_started' in f for f in frames))


if __name__ == '__main__':
    unittest.main()
