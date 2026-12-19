'''纯逻辑验证：状态机变更指令、工具参数准备与上下文策略。

不需要数据库、不需要模型、不需要端口。
'''

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from stsd.agent import context, state, tools

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


def make_ids():
    counter = {'value': 0}

    def new_id(prefix: str) -> str:
        counter['value'] += 1
        return f'{prefix}_{counter["value"]}'

    return new_id


def new_state() -> state.SessionState:
    return state.SessionState.start(
        session_id='ses_1',
        actor_id='actor-1',
        project_id='proj_1',
        prompt='创建一个目录',
        references=(),
        user_message_id='msg_1',
        now=NOW,
    )


def awaiting_op_state() -> state.SessionState:
    base = new_state()
    operation = state.make_operation(
        'ses_1',
        'create_section',
        {'name': '登录', 'parent_id': None},
        'call_1',
        operation_id='op_1',
        created_at=NOW,
    )
    transition = base.end_turn((), (operation,), now=NOW)
    return transition.apply(base)


class SessionStateTest(unittest.TestCase):
    def test_start_is_running_with_first_user_message(self) -> None:
        current = new_state()
        self.assertEqual(current.status, 'running')
        self.assertEqual([message.role for message in current.messages], ['user'])
        self.assertEqual(current.messages[0].seq, 1)
        self.assertEqual(current.title, '创建一个目录')

    def test_begin_turn_discards_pending_and_closes_tool_calls(self) -> None:
        current = awaiting_op_state()
        self.assertEqual(current.status, 'awaiting_op')
        transition = current.begin_turn(
            '算了',
            (),
            user_message_id='msg_2',
            now=NOW,
            new_id=make_ids(),
        )
        updated = transition.apply(current)
        self.assertEqual(updated.status, 'running')
        self.assertEqual(updated.operations[0].status, 'discarded')
        self.assertEqual(
            [message.role for message in updated.messages],
            ['user', 'tool', 'user'],
        )
        self.assertEqual(updated.messages[1].content, 'rejected by user')
        self.assertEqual(updated.messages[1].tool_call_id, 'call_1')

    def test_running_session_rejects_new_turn(self) -> None:
        with self.assertRaises(state.SessionBusy):
            new_state().begin_turn(
                '继续', (), user_message_id='msg_2', now=NOW, new_id=make_ids()
            )

    def test_end_turn_keeps_awaiting_op_for_intercepted_writes(self) -> None:
        base = new_state()
        operation = state.make_operation(
            'ses_1',
            'create_section',
            {'name': 'A', 'parent_id': None},
            'call_1',
            operation_id='op_1',
            created_at=NOW,
        )
        transition = base.end_turn((), (operation,), now=NOW)
        updated = transition.apply(base)
        self.assertEqual(updated.status, 'awaiting_op')
        self.assertEqual(updated.pending_operations, (operation,))

    def test_resolve_operation_appends_receipt_and_returns_idle(self) -> None:
        current = awaiting_op_state()
        resolution = current.resolve_operation(
            'op_1',
            state.Approved(result={'node_id': 'sec_1'}),
            now=NOW,
            new_id=make_ids(),
        )
        updated = resolution.apply(current)
        self.assertEqual(updated.status, 'idle')
        self.assertEqual(updated.operations[0].status, 'approved')
        self.assertEqual(updated.messages[-1].role, 'tool')
        self.assertIn('sec_1', updated.messages[-1].content)

    def test_second_resolution_is_rejected(self) -> None:
        current = awaiting_op_state()
        resolution = current.resolve_operation(
            'op_1', state.Rejected(), now=NOW, new_id=make_ids()
        )
        updated = resolution.apply(current)
        with self.assertRaises(state.OperationNotPending):
            updated.resolve_operation(
                'op_1', state.Rejected(), now=NOW, new_id=make_ids()
            )


class WriteToolPreparationTest(unittest.TestCase):
    def test_create_section_payload_is_normalised(self) -> None:
        payload = tools.prepare_write_arguments(
            'create_section', {'name': '  登录模块  '}
        )
        self.assertEqual(payload, {'name': '登录模块', 'parent_id': None})

    def test_set_implementation_fills_source_from_files(self) -> None:
        files = {
            'tests/test_login.py': 'def test_ok():\n    assert True\n',
            'conftest.py': '',
        }
        payload = tools.prepare_write_arguments(
            'set_implementation',
            {
                'testpoint_id': 'tp_1',
                'revision_ver': 1,
                'implementation': {
                    'requirements': {'python_version': '3.14'},
                    'runtime_spec': {'main_file': 'tests/test_login.py'},
                },
                'files': files,
            },
        )
        implementation = payload['implementation']
        self.assertEqual(implementation['kind'], 'pytest')
        self.assertEqual(implementation['inputs'], ['base_url'])
        paths = {
            item['path'] for item in implementation['source']['files']
        }
        self.assertEqual(paths, set(files))

    def test_invalid_write_arguments_raise_argument_error(self) -> None:
        with self.assertRaises(tools.ToolArgumentError):
            tools.prepare_write_arguments('create_section', {'name': ''})


class ContextPolicyTest(unittest.TestCase):
    def test_batch_threshold_counts_testpoint_references(self) -> None:
        refs = tuple(
            state.ContextReference(kind='testpoint', target_id=f'tp_{i}')
            for i in range(6)
        )
        self.assertTrue(context.should_batch(refs, 5))
        self.assertFalse(context.should_batch(refs[:5], 5))

    def test_hydrated_block_is_appended_after_current_user_message(self) -> None:
        current = new_state()
        prepared = context.PreparedContext(
            ambient='环境', hydrated='<references>详情</references>'
        )
        messages = context.build_llm_messages(current, prepared)
        self.assertEqual(messages[0].role, 'system')
        self.assertIn('环境', messages[0].content)
        self.assertEqual(messages[-1].role, 'user')
        self.assertIn('<references>', messages[-1].content)


    def test_build_llm_messages_self_heals_dangling_tool_calls(self) -> None:
        base = new_state()
        assistant = state.make_message(
            'assistant',
            '',
            message_id='msg_a',
            created_at=NOW,
            tool_calls=(
                state.ToolCall(
                    call_id='call_orphan',
                    name='create_section',
                    arguments='{"name": "登录"}',
                ),
            ),
        )
        follow_up = state.make_message(
            'user', '继续', message_id='msg_u2', created_at=NOW
        )
        corrupted = base.end_turn((assistant, follow_up), now=NOW).apply(base)
        prepared = context.PreparedContext(ambient='env', hydrated='')

        messages = context.build_llm_messages(corrupted, prepared)
        self.assertEqual(
            [m.role for m in messages],
            ['system', 'user', 'assistant', 'tool', 'user'],
        )
        self.assertEqual(messages[3].tool_call_id, 'call_orphan')
        self.assertIn('TURN_ABORTED', messages[3].content)


if __name__ == '__main__':
    unittest.main()
