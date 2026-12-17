'''Agent 端到端测试：真实装配 + 假模型客户端 + HTTP/SSE 全链路。

覆盖：SSE 帧顺序、会话恢复、写工具拦截与审批后真实写入用例库、审批时的
业务冲突、上下文引用从真实 Access/用例库读取展开。模型调用由脚本化客户端
替代，不打真实网络。
'''

from __future__ import annotations

import json
import os
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from stsd.agent.errors import LLMProviderError
from stsd.agent.ports import (
    LLMCompleted,
    LLMRequest,
    LLMTextDelta,
    LLMToolCall,
)
from stsd.api import create_app
from stsd.config import get_engine
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.execution import RevisionResult
from stsd.task.planning import CreateTask
from stsd.task.results import RecordTaskResults
from tests.auth_helpers import register_and_login


class ScriptedLLM:
    '''按脚本顺序产出一轮模型输出，并记录收到的请求。'''

    def __init__(self) -> None:
        self.scripts: list[dict] = []
        self.requests: list[LLMRequest] = []

    def push(self, **script) -> None:
        self.scripts.append(script)

    def stream(self, request: LLMRequest) -> Iterator[object]:
        self.requests.append(request)
        if not self.scripts:
            raise LLMProviderError('scripted model failure')
        script = self.scripts.pop(0)
        for delta in script.get('deltas', []):
            yield LLMTextDelta(delta=delta)
        yield LLMCompleted(
            text=script.get('text', ''),
            tool_calls=tuple(script.get('tool_calls', ())),
        )


def parse_sse(body: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for block in body.split('\n\n'):
        block = block.strip('\n')
        if not block:
            continue
        event = ''
        data = '{}'
        for line in block.split('\n'):
            if line.startswith('event: '):
                event = line.removeprefix('event: ')
            elif line.startswith('data: '):
                data = line.removeprefix('data: ')
        frames.append((event, json.loads(data)))
    return frames


class AgentEndToEndTest(unittest.TestCase):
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
        self.llm = ScriptedLLM()
        self.engine = get_engine(f'sqlite:///{base / "agent.db"}')
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / 'files'),
            llm=self.llm,
            start_worker=False,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers, user = register_and_login(
            self.client, 'Alice', 'alice@example.com'
        )
        self.client.headers.update(self.headers)
        self.user_id = user['user_id']
        project = self.client.post(
            '/api/projects',
            headers=self.headers,
            json={
                'name': 'Demo',
                'web_config': {
                    'default_env_id': 'default',
                    'environments': [
                        {
                            'id': 'default',
                            'name': '默认环境',
                            'base_url': 'http://example.test',
                        }
                    ],
                },
            },
        ).json()
        self.project_id = project['project_id']
        self.client.post(
            f'/api/projects/{self.project_id}/versions',
            headers=self.headers,
            json={
                'proj_ver': 'v0.1',
                'docs': [
                    {'kind': 'requirements', 'text': '需求：登录'},
                    {
                        'kind': 'openapi',
                        'text': '{"openapi": "3.0.3", "paths": {}}',
                    },
                ],
            },
        )
        section = self.client.post(
            f'/api/projects/{self.project_id}/library/sections',
            headers=self.headers,
            json={'name': '模块', 'parent_id': None},
        ).json()
        self.section_id = section['node_id']

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def new_testpoint(self, name: str = '登录成功') -> dict:
        response = self.client.post(
            f'/api/projects/{self.project_id}/library/testpoints',
            headers=self.headers,
            json={
                'section_id': self.section_id,
                'name': name,
                'proj_ver': 'v0.1',
                'description': '登录后应返回令牌',
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def start_session(self, prompt: str, references: list | None = None):
        response = self.client.post(
            f'/api/projects/{self.project_id}/agent/sessions',
            headers=self.headers,
            json={'prompt': prompt, 'references': references or []},
        )
        return response

    def chat(self, session_id: str, prompt: str):
        return self.client.post(
            f'/api/agent/sessions/{session_id}/chat',
            headers=self.headers,
            json={'prompt': prompt, 'references': []},
        )

    def get_session(self, session_id: str) -> dict:
        response = self.client.get(
            f'/api/agent/sessions/{session_id}', headers=self.headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def decide(
        self,
        session_id: str,
        operation_id: str,
        action: str = 'approve',
    ):
        return self.client.post(
            f'/api/agent/sessions/{session_id}/decisions',
            headers=self.headers,
            json={
                'decisions': [
                    {'operation_id': operation_id, 'action': action}
                ]
            },
        )

    # ------------------------------------------------------------------
    # 用例
    # ------------------------------------------------------------------
    def test_plain_turn_streams_and_session_recovers(self) -> None:
        self.llm.push(deltas=['根据需求，'], text='根据需求，建议先规划登录测试点。')
        response = self.start_session('帮我规划测试点')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('text/event-stream', response.headers['content-type'])

        frames = parse_sse(response.text)
        names = [name for name, _ in frames]
        self.assertEqual(names[0], 'session_started')
        self.assertEqual(names[-1], 'done')
        self.assertIn('message_delta', names)
        session_id = frames[0][1]['session_id']
        self.assertEqual(frames[-1][1]['status'], 'idle')
        self.assertEqual(frames[-1][1]['pending_operation_ids'], [])

        view = self.get_session(session_id)
        self.assertEqual(view['status'], 'idle')
        self.assertEqual(
            [message['role'] for message in view['messages']],
            ['user', 'assistant'],
        )
        self.assertEqual(view['messages'][1]['content'], '根据需求，建议先规划登录测试点。')

        sessions = self.client.get(
            f'/api/projects/{self.project_id}/agent/sessions',
            headers=self.headers,
        ).json()
        self.assertEqual(sessions[0]['session_id'], session_id)

    def test_write_tool_intercepted_then_approved_writes_library(self) -> None:
        self.llm.push(
            tool_calls=[
                LLMToolCall(
                    'call_1',
                    'create_section',
                    json.dumps({'name': '新增目录'}),
                )
            ]
        )
        frames = parse_sse(self.start_session('建一个目录').text)
        names = [name for name, _ in frames]
        self.assertIn('operation_created', names)
        operation = next(
            data for name, data in frames if name == 'operation_created'
        )
        self.assertEqual(operation['kind'], 'create_section')
        self.assertEqual(operation['status'], 'pending')
        done = frames[-1][1]
        self.assertEqual(done['status'], 'awaiting_op')
        self.assertEqual(done['pending_operation_ids'], [operation['operation_id']])

        self.llm.push(text='目录已创建。', deltas=['目录已创建。'])
        session_id = frames[0][1]['session_id']
        response = self.decide(session_id, operation['operation_id'])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('text/event-stream', response.headers['content-type'])
        frames = parse_sse(response.text)
        names = [name for name, _ in frames]
        self.assertEqual(names[0], 'session_started')
        self.assertEqual(names[-1], 'done')
        self.assertEqual(frames[-1][1]['status'], 'idle')
        session_id = frames[0][1]['session_id']
        view = self.get_session(session_id)
        self.assertEqual(view['status'], 'idle')
        self.assertEqual(view['operations'][0]['status'], 'approved')
        self.assertTrue(view['operations'][0]['result']['node_id'])
        # 审批后自动续跑：最后一条是 continuation 的 assistant 回复。
        self.assertEqual(view['messages'][-1]['role'], 'assistant')
        self.assertEqual(view['messages'][-1]['content'], '目录已创建。')

        tree = self.client.get(
            f'/api/projects/{self.project_id}/library/tree',
            headers=self.headers,
        ).json()
        self.assertIn('新增目录', [node['name'] for node in tree])

    def test_batch_decisions_resolve_all_operations_once(self) -> None:
        self.llm.push(
            tool_calls=[
                LLMToolCall(
                    'call_a',
                    'create_section',
                    json.dumps({'name': '批量目录'}),
                ),
                LLMToolCall(
                    'call_b',
                    'create_section',
                    json.dumps({'name': '批量目录二'}),
                ),
            ]
        )
        frames = parse_sse(self.start_session('批量建目录').text)
        session_id = frames[0][1]['session_id']
        operations = [
            data for name, data in frames if name == 'operation_created'
        ]
        self.assertEqual(len(operations), 2)
        done = frames[-1][1]
        self.assertEqual(done['status'], 'awaiting_op')
        self.assertEqual(len(done['pending_operation_ids']), 2)

        self.llm.push(text='两个目录都已创建。', deltas=['两个目录都已创建。'])
        response = self.client.post(
            f'/api/agent/sessions/{session_id}/decisions',
            headers=self.headers,
            json={
                'decisions': [
                    {
                        'operation_id': operations[0]['operation_id'],
                        'action': 'approve',
                    },
                    {
                        'operation_id': operations[1]['operation_id'],
                        'action': 'discard',
                    },
                ]
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(
            'text/event-stream', response.headers['content-type']
        )
        frames = parse_sse(response.text)
        self.assertEqual(frames[-1][0], 'done')
        self.assertEqual(frames[-1][1]['status'], 'idle')
        self.assertEqual(frames[-1][1]['pending_operation_ids'], [])

        view = self.get_session(session_id)
        self.assertEqual(view['status'], 'idle')
        self.assertEqual(
            [op['status'] for op in view['operations']],
            ['approved', 'discarded'],
        )
        tool_messages = [
            message
            for message in view['messages']
            if message['role'] == 'tool'
        ]
        self.assertEqual(
            {message['tool_call_id'] for message in tool_messages},
            {'call_a', 'call_b'},
        )
        self.assertEqual(view['messages'][-1]['content'], '两个目录都已创建。')

    def test_approve_business_conflict_marks_operation_discarded(self) -> None:
        self.llm.push(
            tool_calls=[
                LLMToolCall(
                    'call_1',
                    'create_section',
                    json.dumps(
                        {'name': '子目录', 'parent_id': self.section_id}
                    ),
                )
            ]
        )
        frames = parse_sse(self.start_session('建一个子目录').text)
        operation = next(
            data for name, data in frames if name == 'operation_created'
        )
        # 等待审批期间父目录被删除。
        self.client.delete(
            f'/api/library/nodes/{self.section_id}', headers=self.headers
        )

        self.llm.push(text='目标目录已不存在。')
        session_id = frames[0][1]['session_id']
        response = self.decide(session_id, operation['operation_id'])
        self.assertEqual(response.status_code, 200, response.text)
        frames = parse_sse(response.text)
        self.assertEqual(frames[-1][0], 'done')
        session_id = frames[0][1]['session_id']
        view = self.get_session(session_id)
        self.assertEqual(view['status'], 'idle')
        rejected = view['operations'][0]
        self.assertEqual(rejected['status'], 'discarded')
        self.assertEqual(rejected['error_code'], 'NODE_DELETED')
        tool_messages = [
            message
            for message in view['messages']
            if message['role'] == 'tool'
        ]
        self.assertTrue(tool_messages)
        self.assertIn('NODE_DELETED', tool_messages[-1]['content'])

    def test_references_hydrated_from_real_project(self) -> None:
        testpoint = self.new_testpoint('登录成功返回令牌')
        self.llm.push(text='好的。')
        response = self.start_session(
            '为这个测试点生成实现',
            references=[
                {'kind': 'testpoint', 'target_id': testpoint['node_id']},
            ],
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(parse_sse(response.text)[-1][0], 'done')

        request = self.llm.requests[-1]
        system = request.messages[0].content
        self.assertIn(self.project_id, system)
        self.assertIn('v0.1', system)
        # 当轮引用展开作为附加的 user 上下文块出现。
        user_contents = [
            message.content
            for message in request.messages
            if message.role == 'user'
        ]
        hydrated = '\n'.join(user_contents)
        self.assertIn('登录成功返回令牌', hydrated)
        self.assertIn('登录后应返回令牌', hydrated)

    def test_missing_reference_rejected_before_stream(self) -> None:
        response = self.start_session(
            '分析这个测试点',
            references=[
                {'kind': 'testpoint', 'target_id': 'tp_missing'},
            ],
        )
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(response.json()['error']['code'], 'TESTPOINT_NOT_FOUND')

        sessions = self.client.get(
            f'/api/projects/{self.project_id}/agent/sessions',
            headers=self.headers,
        ).json()
        self.assertEqual(sessions, [])

    def test_chat_after_pending_operation_discards_it(self) -> None:
        self.llm.push(
            tool_calls=[
                LLMToolCall(
                    'call_1',
                    'create_section',
                    json.dumps({'name': '待定目录'}),
                )
            ]
        )
        frames = parse_sse(self.start_session('建个目录').text)
        session_id = frames[0][1]['session_id']
        self.assertEqual(frames[-1][1]['status'], 'awaiting_op')

        self.llm.push(text='那就先不建了。')
        response = self.chat(session_id, '算了，先不建')
        self.assertEqual(response.status_code, 200, response.text)
        frames = parse_sse(response.text)
        self.assertEqual(frames[-1][1]['status'], 'idle')

        view = self.get_session(session_id)
        self.assertEqual(view['operations'][0]['status'], 'discarded')
        self.assertEqual(
            [message['role'] for message in view['messages']],
            ['user', 'assistant', 'tool', 'user', 'assistant'],
        )

    def test_llm_failure_streams_error_frame_and_idles(self) -> None:
        # 不 push 脚本，模型客户端在请求时抛错。
        response = self.start_session('会失败的一轮')
        self.assertEqual(response.status_code, 200, response.text)
        frames = parse_sse(response.text)
        names = [name for name, _ in frames]
        self.assertEqual(names[0], 'session_started')
        self.assertEqual(names[-1], 'error')
        self.assertEqual(frames[-1][1]['error']['code'], 'LLM_PROVIDER_ERROR')

        session_id = frames[0][1]['session_id']
        view = self.get_session(session_id)
        self.assertEqual(view['status'], 'idle')



    def test_version_section_and_run_references(self) -> None:
        context = self.app.state.context
        task = context.task.planning.create_task(
            CreateTask(project_id=self.project_id, project_version='v0.1')
        )
        context.task.results.record_task_results(
            RecordTaskResults(
                task_id=task.task_id,
                run_id='run_e2e',
                results=(
                    RevisionResult(
                        testpoint_id='tp_1',
                        revision_ver=1,
                        status='failed',
                        output='AssertionError: token missing',
                    ),
                ),
            )
        )

        self.llm.push(text='已查看。')
        response = self.start_session(
            '分析这些上下文',
            references=[
                {'kind': 'project_version', 'target_id': 'v0.1'},
                {'kind': 'section', 'target_id': self.section_id},
                {'kind': 'task_run', 'target_id': 'run_e2e'},
            ],
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(parse_sse(response.text)[-1][0], 'done')

        request = self.llm.requests[-1]
        hydrated = '\n'.join(
            message.content
            for message in request.messages
            if message.role == 'user'
        )
        self.assertIn('需求：登录', hydrated)
        self.assertIn('模块', hydrated)
        self.assertIn('run_e2e', hydrated)
        self.assertIn('AssertionError: token missing', hydrated)

    def test_batch_testpoint_references_use_summary_table(self) -> None:
        for index in range(6):
            self.new_testpoint(f'测试点{index}')
        testpoint_ids = [
            node['node_id']
            for node in self.client.get(
                f'/api/projects/{self.project_id}/library/tree',
                headers=self.headers,
                params={'section_id': self.section_id},
            ).json()
            if node['node_type'] == 'testpoint'
        ]
        self.assertEqual(len(testpoint_ids), 6)

        self.llm.push(text='收到。')
        response = self.start_session(
            '批量升级这些测试点',
            references=[
                {'kind': 'testpoint', 'target_id': testpoint_id}
                for testpoint_id in testpoint_ids
            ],
        )
        self.assertEqual(response.status_code, 200, response.text)

        request = self.llm.requests[-1]
        hydrated = '\n'.join(
            message.content
            for message in request.messages
            if message.role == 'user'
        )
        self.assertIn('批量引用摘要', hydrated)
        self.assertIn(testpoint_ids[0], hydrated)

    def test_environment_write_tool_is_approved_without_storing_secrets(
        self,
    ) -> None:
        secrets = (
            'real-admin-token',
            'real-password',
            'real-client-secret',
            'real-var-secret',
        )
        arguments = {
            'env_id': 'default',
            'name': '默认环境（已配置鉴权）',
            'base_url': 'http://example.test',
            'variables': {
                'API_TOKEN': 'real-var-secret',
                'PLAIN': 'plain',
            },
            'auth_profiles': {
                'admin': {
                    'kind': 'bearer',
                    'token': 'real-admin-token',
                },
                'member': {
                    'kind': 'http_login',
                    'login_url': '/auth/login',
                    'headers': {
                        'X-Client-Secret': 'real-client-secret'
                    },
                    'body': {
                        'username': 'alice',
                        'password': 'real-password',
                    },
                    'token_path': 'data.token',
                },
            },
        }
        self.llm.push(
            tool_calls=[
                LLMToolCall(
                    'call_env',
                    'upsert_project_environment',
                    json.dumps(arguments),
                )
            ]
        )
        response = self.start_session('配置项目鉴权环境')
        self.assertEqual(response.status_code, 200, response.text)
        for secret in secrets:
            self.assertNotIn(secret, response.text)
        frames = parse_sse(response.text)
        operation = next(
            data for name, data in frames if name == 'operation_created'
        )
        self.assertEqual(operation['kind'], 'upsert_project_environment')
        self.assertEqual(operation['status'], 'pending')
        session_id = frames[0][1]['session_id']

        self.llm.push(text='环境配置已提交。', deltas=['环境配置已提交。'])
        response = self.decide(session_id, operation['operation_id'])
        self.assertEqual(response.status_code, 200, response.text)
        frames = parse_sse(response.text)
        self.assertEqual(frames[-1][0], 'done')
        self.assertEqual(frames[-1][1]['status'], 'idle')

        view = self.get_session(session_id)
        approved = view['operations'][0]
        self.assertEqual(approved['status'], 'approved')
        self.assertEqual(
            approved['result']['unconfigured_secrets'],
            [
                'variables.API_TOKEN',
                'auth_profiles.admin.token',
                'auth_profiles.member.headers.X-Client-Secret',
                'auth_profiles.member.body.password',
            ],
        )

        environments = self.client.get(
            f'/api/projects/{self.project_id}/environments',
            headers=self.headers,
        ).json()
        environment = next(
            env
            for env in environments['environments']
            if env['id'] == 'default'
        )
        self.assertEqual(environment['name'], '默认环境（已配置鉴权）')
        self.assertEqual(
            environment['variables']['API_TOKEN'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(environment['variables']['PLAIN'], 'plain')
        self.assertEqual(
            environment['auth_profiles']['admin']['token'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        member = environment['auth_profiles']['member']
        self.assertEqual(
            member['headers']['X-Client-Secret'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        self.assertEqual(
            member['body']['password'],
            {'value': None, 'is_set': False, 'hint': ''},
        )
        environment_text = json.dumps(environment, ensure_ascii=False)
        for secret in secrets:
            self.assertNotIn(secret, environment_text)


if __name__ == '__main__':
    unittest.main()
