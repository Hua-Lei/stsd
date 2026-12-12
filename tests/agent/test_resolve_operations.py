'''会话级批量审批决议（ResolveOperations）的验收测试。'''

from __future__ import annotations

import sys
import unittest
from pathlib import Path

# ``uv run pytest`` 以 console script 启动时不会把仓库根目录放进 sys.path。
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from stsd.agent import (
    OperationDecision,
    ResolveOperations,
    SessionBusy,
    SessionNotFound,
)
from stsd.agent.errors import (
    InvalidArgument,
    OperationNotFound,
    OperationNotPending,
    ToolFailure,
)
from stsd.agent.events import SessionStarted, TurnDone
from stsd.agent.ids import now_utc
from tests.test_agent_service import (
    ACTOR,
    AgentServiceTest,
    FakeWriter,
    tool_call,
    tool_script,
)


def create_section_call(
    call_id: str = 'call_section', name: str = '模块'
):
    return tool_call(call_id, 'create_section', f'{{"name": "{name}"}}')


def add_testpoint_call(call_id: str = 'call_add'):
    return tool_call(
        call_id,
        'add_testpoint',
        '{"section_id": "sec_1", "proj_ver": "v0.1", '
        '"name": "登录成功", "description": "返回令牌"}',
    )


def revise_testpoint_call(call_id: str = 'call_revise'):
    return tool_call(
        call_id,
        'revise_testpoint',
        '{"testpoint_id": "tp_1", "proj_ver": "v0.1", '
        '"name": "登录成功（修订）", "description": "补充说明"}',
    )


class SelectiveFailingWriter(FakeWriter):
    '''只让指定 kind 的写库调用抛业务冲突。'''

    def __init__(self, fail_kind: str) -> None:
        super().__init__()
        self.fail_kind = fail_kind

    def _record(self, kind, *args, result):
        self.calls.append((kind, *args))
        if kind == self.fail_kind:
            raise ToolFailure('NODE_DELETED', '目标在审批期间被删除')
        return result


class ResolveOperationsTest(AgentServiceTest):
    def resolve(
        self,
        session_id: str,
        decisions: list[OperationDecision],
        *,
        actor_id: str = ACTOR,
    ):
        return self.app.resolve_operations(
            ResolveOperations(
                actor_id=actor_id,
                session_id=session_id,
                decisions=decisions,
            )
        )

    def resolve_stream(
        self,
        session_id: str,
        decisions: list[OperationDecision],
        *,
        actor_id: str = ACTOR,
    ):
        turn = self.app.resolve_operations_stream(
            ResolveOperations(
                actor_id=actor_id,
                session_id=session_id,
                decisions=decisions,
            )
        )
        return turn, list(turn.events)

    def test_single_approve_writes_and_continues_once(self) -> None:
        awaiting, _ = self.start_awaiting_write(create_section_call())
        operation_id = awaiting.operations[0].operation_id
        self.llm.add({'deltas': ['已创建'], 'text': '目录已创建。'})

        view = self.resolve(
            awaiting.session_id,
            [OperationDecision(operation_id, 'approve')],
        )

        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations[0].status, 'approved')
        self.assertEqual(
            self.writer.calls,
            [('create_section', ACTOR, 'proj_1', None, '模块')],
        )
        tool_messages = [m for m in view.messages if m.role == 'tool']
        self.assertEqual(len(tool_messages), 1)
        self.assertIn('approved', tool_messages[0].content)
        self.assertEqual(len(self.llm.requests), 2)
        self.assertEqual(self.current_session_status(), 'idle')

    def test_single_discard_writes_rejected_receipt(self) -> None:
        awaiting, _ = self.start_awaiting_write(create_section_call())
        operation_id = awaiting.operations[0].operation_id
        self.llm.add({'deltas': ['好的'], 'text': '已放弃。'})

        view = self.resolve(
            awaiting.session_id,
            [OperationDecision(operation_id, 'discard')],
        )

        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations[0].status, 'discarded')
        self.assertIsNone(view.operations[0].error_code)
        receipts = [m for m in view.messages if m.role == 'tool']
        self.assertEqual(receipts[0].content, 'rejected by user')
        self.assertEqual(self.writer.calls, [])
        self.assertEqual(len(self.llm.requests), 2)

    def test_mixed_batch_continues_once_and_keeps_all_receipts(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            create_section_call('call_a'),
            add_testpoint_call('call_b'),
            revise_testpoint_call('call_c'),
        )
        by_kind = {op.kind: op for op in awaiting.operations}
        self.assertEqual(len(by_kind), 3)
        self.llm.add({'deltas': ['都处理完了'], 'text': '都处理完了。'})

        view = self.resolve(
            awaiting.session_id,
            [
                OperationDecision(by_kind['create_section'].operation_id, 'approve'),
                OperationDecision(by_kind['add_testpoint'].operation_id, 'discard'),
                OperationDecision(by_kind['revise_testpoint'].operation_id, 'approve'),
            ],
        )

        self.assertEqual(view.status, 'idle')
        statuses = {op.kind: op.status for op in view.operations}
        self.assertEqual(
            statuses,
            {
                'create_section': 'approved',
                'add_testpoint': 'discarded',
                'revise_testpoint': 'approved',
            },
        )
        self.assertEqual(
            [call[0] for call in self.writer.calls],
            ['create_section', 'revise_testpoint'],
        )
        # 整批只续跑一次，历史里三条工具回执都在。
        self.assertEqual(len(self.llm.requests), 2)
        continuation = self.llm.requests[1]
        tool_messages = [
            message
            for message in continuation.messages
            if message.role == 'tool'
        ]
        self.assertEqual(
            {message.tool_call_id for message in tool_messages},
            {'call_a', 'call_b', 'call_c'},
        )
        self.assertEqual(view.messages[-1].content, '都处理完了。')

    def test_partial_batch_returns_static_stream_and_keeps_pending(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            create_section_call('call_a'),
            add_testpoint_call('call_b'),
            revise_testpoint_call('call_c'),
        )
        by_kind = {op.kind: op for op in awaiting.operations}

        turn, events = self.resolve_stream(
            awaiting.session_id,
            [
                OperationDecision(by_kind['create_section'].operation_id, 'approve'),
                OperationDecision(by_kind['add_testpoint'].operation_id, 'discard'),
            ],
        )

        self.assertEqual(
            [type(event) for event in events],
            [SessionStarted, TurnDone],
        )
        done = events[-1]
        assert isinstance(done, TurnDone)
        self.assertEqual(done.status, 'awaiting_op')
        self.assertEqual(
            done.pending_operation_ids,
            (by_kind['revise_testpoint'].operation_id,),
        )
        # 没有触发任何续跑模型调用。
        self.assertEqual(len(self.llm.requests), 1)
        view = self.session_view(awaiting.session_id)
        self.assertEqual(view.status, 'awaiting_op')
        statuses = {op.kind: op.status for op in view.operations}
        self.assertEqual(statuses['create_section'], 'approved')
        self.assertEqual(statuses['add_testpoint'], 'discarded')
        self.assertEqual(statuses['revise_testpoint'], 'pending')

    def test_invalid_batch_is_rejected_before_any_side_effect(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            create_section_call(),
            add_testpoint_call(),
        )
        first, second = awaiting.operations[0], awaiting.operations[1]

        cases = [
            ('duplicate', [
                OperationDecision(first.operation_id, 'approve'),
                OperationDecision(first.operation_id, 'discard'),
            ], InvalidArgument),
            ('missing', [
                OperationDecision(first.operation_id, 'approve'),
                OperationDecision('op_missing', 'discard'),
            ], OperationNotFound),
        ]
        for label, decisions, error in cases:
            with self.subTest(label):
                with self.assertRaises(error):
                    self.resolve(awaiting.session_id, decisions)
                self.assertEqual(self.writer.calls, [])
                view = self.session_view(awaiting.session_id)
                self.assertEqual(
                    [op.status for op in view.operations],
                    ['pending', 'pending'],
                )

        # 跨会话的操作 id 同样在整批前置校验阶段被拒绝。
        other, _ = self.start_awaiting_write(create_section_call('call_other'))
        other_operation = other.operations[0].operation_id
        with self.assertRaises(OperationNotFound):
            self.resolve(
                awaiting.session_id,
                [
                    OperationDecision(first.operation_id, 'approve'),
                    OperationDecision(other_operation, 'discard'),
                ],
            )
        self.assertEqual(self.writer.calls, [])
        self.assertEqual(
            self.session_view(awaiting.session_id).operations[0].status,
            'pending',
        )

    def test_non_pending_in_batch_blocks_earlier_items(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            create_section_call(),
            add_testpoint_call(),
        )
        first, second = awaiting.operations[0], awaiting.operations[1]
        # 先单独拒绝第二条，会话仍有第一条 pending，不触发续跑。
        partial = self.resolve(
            awaiting.session_id,
            [OperationDecision(second.operation_id, 'discard')],
        )
        self.assertEqual(partial.status, 'awaiting_op')

        with self.assertRaises(OperationNotPending):
            self.resolve(
                awaiting.session_id,
                [
                    OperationDecision(first.operation_id, 'approve'),
                    OperationDecision(second.operation_id, 'approve'),
                ],
            )
        self.assertEqual(self.writer.calls, [])
        view = self.session_view(awaiting.session_id)
        self.assertEqual(view.operations[0].status, 'pending')

    def test_business_error_folds_into_receipt_and_batch_continues(self) -> None:
        self.writer = SelectiveFailingWriter('add_testpoint')
        self._build_app(llm=self.llm)
        awaiting, _ = self.start_awaiting_write(
            create_section_call('call_a'),
            add_testpoint_call('call_b'),
            revise_testpoint_call('call_c'),
        )
        by_kind = {op.kind: op for op in awaiting.operations}
        self.llm.add({'deltas': ['完成'], 'text': '处理完成。'})

        view = self.resolve(
            awaiting.session_id,
            [
                OperationDecision(by_kind['create_section'].operation_id, 'approve'),
                OperationDecision(by_kind['add_testpoint'].operation_id, 'approve'),
                OperationDecision(by_kind['revise_testpoint'].operation_id, 'approve'),
            ],
        )

        statuses = {op.kind: op for op in view.operations}
        self.assertEqual(statuses['create_section'].status, 'approved')
        self.assertEqual(statuses['add_testpoint'].status, 'discarded')
        self.assertEqual(
            statuses['add_testpoint'].error_code, 'NODE_DELETED'
        )
        self.assertEqual(statuses['revise_testpoint'].status, 'approved')
        self.assertEqual(
            [call[0] for call in self.writer.calls],
            ['create_section', 'add_testpoint', 'revise_testpoint'],
        )
        receipts = {
            message.tool_call_id: message.content
            for message in view.messages
            if message.role == 'tool'
        }
        self.assertIn('NODE_DELETED', receipts['call_b'])
        self.assertIn('approved', receipts['call_a'])
        self.assertEqual(len(self.llm.requests), 2)

    def test_empty_and_malformed_decisions_are_rejected(self) -> None:
        awaiting, _ = self.start_awaiting_write(create_section_call())
        operation_id = awaiting.operations[0].operation_id

        with self.assertRaises(InvalidArgument):
            self.resolve(awaiting.session_id, [])
        with self.assertRaises(InvalidArgument):
            self.resolve(
                awaiting.session_id,
                [OperationDecision('   ', 'approve')],
            )
        with self.assertRaises(InvalidArgument):
            self.resolve(
                awaiting.session_id,
                [OperationDecision(operation_id, 'unknown')],  # type: ignore[arg-type]
            )
        self.assertEqual(self.writer.calls, [])

    def test_running_or_claimed_session_is_busy(self) -> None:
        awaiting, _ = self.start_awaiting_write(create_section_call())
        operation_id = awaiting.operations[0].operation_id

        self.force_status(awaiting.session_id, 'running')
        with self.assertRaises(SessionBusy):
            self.resolve(
                awaiting.session_id,
                [OperationDecision(operation_id, 'approve')],
            )
        self.assertEqual(self.writer.calls, [])

        self.force_status(awaiting.session_id, 'awaiting_op')
        self.assertTrue(
            self.store.claim_operation(operation_id, now=now_utc())
        )
        with self.assertRaises(SessionBusy):
            self.resolve(
                awaiting.session_id,
                [OperationDecision(operation_id, 'approve')],
            )
        self.store.release_claim(operation_id)
        self.assertEqual(self.writer.calls, [])

    def test_unknown_actor_cannot_resolve(self) -> None:
        awaiting, _ = self.start_awaiting_write(create_section_call())
        operation_id = awaiting.operations[0].operation_id
        with self.assertRaises(SessionNotFound):
            self.resolve(
                awaiting.session_id,
                [OperationDecision(operation_id, 'approve')],
                actor_id='actor-other',
            )
        self.assertEqual(self.writer.calls, [])


if __name__ == '__main__':
    unittest.main()
