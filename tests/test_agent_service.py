'''Agent 服务层的开发期验证测试。

用真实 SQLite 临时库、真持久化外壳与 ``build_agent_app`` 装配，外部端口与模型
客户端全部换成 fake；覆盖会话状态机、工具循环、审批、上下文引用与错误路径。
tests/ 被 .gitignore 忽略，本文件不属于交付代码。
'''

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from stsd.agent import (
    AgentDeps,
    AgentEvent,
    AgentSettings,
    Chat,
    ContextReference,
    GetSession,
    ListSessions,
    OperationDecision,
    ResolveOperations,
    SessionTurn,
    SessionView,
    StartSession,
    build_agent_app,
)
from stsd.agent import store as agent_store
from stsd.agent.engine import MAX_STEPS_MESSAGE
from stsd.agent.errors import (
    InvalidArgument,
    LLMProviderError,
    OperationNotFound,
    OperationNotPending,
    ProjectNotFound,
    SessionBusy,
    SessionNotFound,
    ToolFailure,
)
from stsd.agent.errors import (
    TestPointNotFound as MissingTestpointError,
)
from stsd.agent.events import (
    MessageDelta,
    OperationCreated,
    SessionStarted,
    ToolCallNotice,
    TurnDone,
    TurnFailed,
)
from stsd.agent.ports import (
    LLMCompleted,
    LLMEvent,
    LLMRequest,
    LLMTextDelta,
    LLMToolCall,
)
from stsd.agent.records import (
    DocumentLookupResult,
    ProjectDocument,
    ProjectDocumentSummary,
    ProjectInfo,
    RevisionDetail,
    RunSummary,
    SectionNode,
)
from stsd.agent.state import Operation
from stsd.agent.store import AgentStore
from stsd.config import get_engine, get_session_factory

PROJECT_ID = 'proj_1'
ACTOR = 'actor-1'
OTHER_ACTOR = 'actor-2'


# ---------------------------------------------------------------------------
# fake 端口
# ---------------------------------------------------------------------------
class FakeProjects:
    def __init__(self) -> None:
        self.project: ProjectInfo | None = ProjectInfo(
            project_id=PROJECT_ID, name='支付平台'
        )
        self.versions: tuple[str, ...] = ('v0.1',)
        self.documents: dict[str, tuple[ProjectDocument, ...]] = {
            'v0.1': (
                ProjectDocument(
                    doc_id='doc-req-1',
                    name='requirements',
                    kind='requirements',
                    text='需求文档',
                ),
            )
        }

    def get_project(self, project_id: str) -> ProjectInfo | None:
        if self.project is None or self.project.project_id != project_id:
            return None
        return self.project

    def list_versions(self, project_id: str) -> tuple[str, ...]:
        return self.versions

    def get_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocument, ...] | None:
        return self.documents.get(proj_ver)

    def list_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocumentSummary, ...] | None:
        documents = self.documents.get(proj_ver)
        if documents is None:
            return None
        return tuple(
            ProjectDocumentSummary(
                doc_id=document.doc_id,
                name=document.name,
                kind=document.kind,
                char_count=len(document.text),
            )
            for document in documents
        )

    def get_version_doc(
        self, project_id: str, proj_ver: str, doc_id: str
    ) -> DocumentLookupResult:
        documents = self.documents.get(proj_ver)
        if documents is None:
            return DocumentLookupResult(version_exists=False)
        for document in documents:
            if document.doc_id == doc_id:
                return DocumentLookupResult(
                    version_exists=True, document=document
                )
        return DocumentLookupResult(version_exists=True)

class FakeLibrary:
    def __init__(self) -> None:
        self.section_tree: dict[str | None, tuple[SectionNode, ...]] = {}
        self.section_paths: dict[str, tuple[str, ...]] = {}
        self.latest: dict[str, RevisionDetail] = {}
        self.details: dict[tuple[str, int], RevisionDetail] = {}
        self.files: dict[tuple[str, int], dict[str, str]] = {}

    def get_section_tree(
        self, project_id: str, section_id: str | None
    ) -> tuple[SectionNode, ...] | None:
        return self.section_tree.get(section_id)

    def find_section_path(
        self, project_id: str, section_id: str
    ) -> tuple[str, ...] | None:
        return self.section_paths.get(section_id)

    def get_testpoint_latest(
        self, project_id: str, testpoint_id: str
    ) -> RevisionDetail | None:
        return self.latest.get(testpoint_id)

    def get_testpoint_detail(
        self, project_id: str, testpoint_id: str, revision_ver: int
    ) -> RevisionDetail | None:
        return self.details.get((testpoint_id, revision_ver))

    def get_implementation_files(
        self, testpoint_id: str, revision_ver: int
    ) -> dict[str, str] | None:
        return self.files.get((testpoint_id, revision_ver))


class FakeTasks:
    """记录审批写任务的调用参数。"""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def create_task(
        self, project_id: str, project_version: str, title: str | None
    ) -> dict[str, Any]:
        self.calls.append(('create_task', project_id, project_version, title))
        return {'task_id': 'task_new'}

    def add_items(
        self, project_id: str, task_id: str, pins: dict[str, int]
    ) -> dict[str, Any]:
        self.calls.append(('add_items', project_id, task_id, dict(pins)))
        return {'task_id': task_id, 'added': []}


class FakeRuns:
    def get_run(self, project_id: str, run_id: str) -> None:
        return None

    def list_runs(
        self, project_id: str, task_id: str | None = None, limit: int = 50
    ) -> tuple[RunSummary, ...]:
        return ()


class FakeWriter:
    '''记录审批写库的调用参数；``error`` 用来模拟业务冲突。'''

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.error: Exception | None = None

    def _record(
        self, kind: str, *args: Any, result: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append((kind, *args))
        if self.error is not None:
            raise self.error
        return result

    def create_section(
        self, actor_id: str, project_id: str, parent_id: str | None, name: str
    ) -> dict[str, Any]:
        return self._record(
            'create_section',
            actor_id,
            project_id,
            parent_id,
            name,
            result={'node_id': 'sec_new'},
        )

    def add_testpoint(
        self,
        actor_id: str,
        project_id: str,
        section_id: str,
        name: str,
        proj_ver: str,
        description: str,
    ) -> dict[str, Any]:
        return self._record(
            'add_testpoint',
            actor_id,
            project_id,
            section_id,
            name,
            proj_ver,
            description,
            result={'testpoint_id': 'tp_new', 'revision_ver': 1},
        )

    def revise_testpoint(
        self,
        actor_id: str,
        testpoint_id: str,
        proj_ver: str,
        name: str,
        description: str,
    ) -> dict[str, Any]:
        return self._record(
            'revise_testpoint',
            actor_id,
            testpoint_id,
            proj_ver,
            name,
            description,
            result={'testpoint_id': testpoint_id, 'revision_ver': 2},
        )

    def set_implementation(
        self,
        actor_id: str,
        testpoint_id: str,
        revision_ver: int,
        implementation: dict[str, Any],
        files: dict[str, str],
    ) -> dict[str, Any]:
        return self._record(
            'set_implementation',
            actor_id,
            testpoint_id,
            revision_ver,
            implementation,
            files,
            result={'testpoint_id': testpoint_id, 'revision_ver': revision_ver},
        )


# ---------------------------------------------------------------------------
# 脚本化模型客户端
# ---------------------------------------------------------------------------
def tool_call(call_id: str, name: str, arguments: str) -> LLMToolCall:
    return LLMToolCall(call_id=call_id, name=name, arguments=arguments)


def tool_script(*calls: LLMToolCall) -> dict[str, Any]:
    return {'text': '', 'tool_calls': list(calls)}


class ScriptedLLM:
    '''按调用顺序消费脚本，并记录每次收到的 ``LLMRequest``。'''

    def __init__(self) -> None:
        self.scripts: list[dict[str, Any]] = []
        self.requests: list[LLMRequest] = []
        self.on_request: Callable[[LLMRequest], None] | None = None

    def add(self, *scripts: dict[str, Any]) -> None:
        self.scripts.extend(scripts)

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        self.requests.append(request)
        if self.on_request is not None:
            self.on_request(request)
        if not self.scripts:
            raise AssertionError('ScriptedLLM 没有可用脚本')
        script = self.scripts.pop(0)
        for delta in script.get('deltas', ()):
            yield LLMTextDelta(delta=delta)
        yield LLMCompleted(
            text=script.get('text', ''),
            tool_calls=tuple(script.get('tool_calls', ())),
        )


class FailingLLM:
    '''流式读到一半时抛错，模拟上游模型故障。'''

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.requests: list[LLMRequest] = []

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        self.requests.append(request)
        yield LLMTextDelta(delta='正在读取上下文')
        raise self.error


# ---------------------------------------------------------------------------
# 测试基类
# ---------------------------------------------------------------------------
class AgentServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmpdir.name) / 'agent.db'
        self.engine = get_engine(f'sqlite:///{db_path}')
        agent_store.metadata.create_all(self.engine)
        self.session_factory = get_session_factory(self.engine)
        self.store = AgentStore(self.session_factory)
        self.projects = FakeProjects()
        self.library = FakeLibrary()
        self.runs = FakeRuns()
        self.writer = FakeWriter()
        self.tasks = FakeTasks()
        self.llm = ScriptedLLM()
        self._build_app()

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmpdir.cleanup()

    # ------------------------------------------------------------------
    # 装配与操作辅助
    # ------------------------------------------------------------------
    def _build_app(
        self,
        settings: AgentSettings | None = None,
        llm: ScriptedLLM | FailingLLM | None = None,
    ) -> None:
        if llm is not None:
            self.llm = llm
        self.settings = settings or AgentSettings()
        deps = AgentDeps(
            projects=self.projects,
            library=self.library,
            runs=self.runs,
            writer=self.writer,
            tasks=self.tasks,
            llm=self.llm,
            settings=self.settings,
        )
        self.app = build_agent_app(self.session_factory, deps)

    def resolve_one(
        self,
        operation_id: str,
        action: str = 'approve',
        *,
        actor_id: str = ACTOR,
        session_id: str | None = None,
    ) -> SessionView:
        if session_id is None:
            operation = self.store.get_operation(operation_id)
            session_id = operation.session_id if operation is not None else ''
        return self.app.resolve_operations(
            ResolveOperations(
                actor_id=actor_id,
                session_id=session_id,
                decisions=[OperationDecision(operation_id, action)],
            )
        )

    def run_start_stream(
        self,
        *,
        prompt: str = '帮我规划测试点',
        references: tuple[ContextReference, ...] = (),
        actor_id: str = ACTOR,
        project_id: str = PROJECT_ID,
    ) -> tuple[SessionTurn, list[AgentEvent]]:
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=actor_id,
                project_id=project_id,
                prompt=prompt,
                references=references,
            )
        )
        return turn, list(turn.events)

    def start_awaiting_write(
        self, *calls: LLMToolCall
    ) -> tuple[SessionView, list[AgentEvent]]:
        '''开一轮会话，模型发起给定的写工具调用，返回 awaiting_op 视图。'''

        self.llm.add(tool_script(*calls))
        turn, events = self.run_start_stream(prompt='帮我处理用例库')
        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'awaiting_op')
        return view, events

    def session_view(
        self, session_id: str, actor_id: str = ACTOR
    ) -> SessionView:
        return self.app.get_session(
            GetSession(actor_id=actor_id, session_id=session_id)
        )

    def load_operation(self, operation_id: str) -> Operation:
        operation = self.store.get_operation(operation_id)
        self.assertIsNotNone(operation)
        assert operation is not None
        return operation

    def force_status(self, session_id: str, status: str) -> None:
        from stsd.agent.ids import now_utc

        state = self.store.get_session(session_id)
        self.assertIsNotNone(state)
        assert state is not None
        self.store.save_state(
            state, replace(state, status=status, updated_at=now_utc())
        )

    def current_session_status(self) -> str:
        summaries = self.app.list_sessions(
            ListSessions(actor_id=ACTOR, project_id=PROJECT_ID)
        )
        self.assertEqual(len(summaries), 1)
        return summaries[0].status

    # ------------------------------------------------------------------
    # 断言辅助
    # ------------------------------------------------------------------
    def assert_history_closed(self, request: LLMRequest) -> None:
        '''每条带 tool_calls 的 assistant 都必须被对应 tool 消息闭合。'''

        open_ids: set[str] = set()
        for message in request.messages:
            if message.role == 'assistant':
                self.assertEqual(
                    open_ids,
                    set(),
                    f'assistant 前仍有未闭合的工具调用: {sorted(open_ids)}',
                )
                open_ids = {call.call_id for call in message.tool_calls}
            elif message.role == 'tool':
                self.assertIsNotNone(message.tool_call_id)
                self.assertIn(message.tool_call_id, open_ids)
                open_ids.discard(message.tool_call_id)
        self.assertEqual(
            open_ids,
            set(),
            f'历史末尾仍有未闭合的工具调用: {sorted(open_ids)}',
        )


# ---------------------------------------------------------------------------
# 1/2：同步与流式的一轮
# ---------------------------------------------------------------------------
class PlainTurnTest(AgentServiceTest):
    def test_plain_text_turn_sync_and_stream(self) -> None:
        self.llm.add({'deltas': ['你好', '！'], 'text': '你好！'})
        turn, events = self.run_start_stream()

        self.assertEqual(
            events[0],
            SessionStarted(
                session_id=turn.session_id,
                project_id=PROJECT_ID,
                status='running',
            ),
        )
        self.assertEqual(
            events[-1],
            TurnDone(
                session_id=turn.session_id,
                status='idle',
                pending_operation_ids=(),
            ),
        )
        self.assertEqual(
            [type(event) for event in events],
            [SessionStarted, MessageDelta, MessageDelta, TurnDone],
        )
        self.assertEqual(
            [event.delta for event in events if isinstance(event, MessageDelta)],
            ['你好', '！'],
        )

        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual([m.role for m in view.messages], ['user', 'assistant'])
        self.assertEqual(view.messages[0].content, '帮我规划测试点')
        self.assertEqual(view.messages[1].content, '你好！')

        self.llm.add({'deltas': ['好的'], 'text': '好的'})
        sync_view = self.app.start_session(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='规划登录测试点'
            )
        )
        self.assertEqual(sync_view.status, 'idle')
        self.assertEqual([m.role for m in sync_view.messages], ['user', 'assistant'])
        self.assertEqual(sync_view.messages[1].content, '好的')

    def test_session_is_running_while_model_loop_is_active(self) -> None:
        observed: list[str] = []
        self.llm.on_request = lambda _request: observed.append(
            self.current_session_status()
        )
        self.llm.add({'text': '好的'})
        turn, events = self.run_start_stream()

        self.assertEqual(observed, ['running'])
        self.assertEqual(events[0].status, 'running')
        self.assertEqual(self.session_view(turn.session_id).status, 'idle')


# ---------------------------------------------------------------------------
# 2：只读工具循环
# ---------------------------------------------------------------------------
class ReadToolLoopTest(AgentServiceTest):
    def test_read_tool_loop_closes_tool_message_history(self) -> None:
        node = SectionNode(
            node_type='section',
            node_id='sec_1',
            parent_id=None,
            name='登录模块',
        )
        self.library.section_tree[None] = (node,)
        self.llm.add(
            tool_script(tool_call('call_1', 'get_section_tree', '{}')),
            {'deltas': ['目录'], 'text': '目录里有一个登录模块'},
        )
        turn, events = self.run_start_stream()

        notices = [event for event in events if isinstance(event, ToolCallNotice)]
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0].tool_call_id, 'call_1')
        self.assertEqual(notices[0].name, 'get_section_tree')
        self.assertEqual(notices[0].arguments, {})
        self.assertEqual(events[0], SessionStarted(
            session_id=turn.session_id,
            project_id=PROJECT_ID,
            status='running',
        ))
        self.assertEqual(events[-1].status, 'idle')

        view = self.session_view(turn.session_id)
        self.assertEqual(
            [m.role for m in view.messages],
            ['user', 'assistant', 'tool', 'assistant'],
        )
        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.messages[1].tool_calls[0].call_id, 'call_1')
        self.assertEqual(view.messages[1].tool_calls[0].name, 'get_section_tree')
        self.assertEqual(view.messages[2].tool_call_id, 'call_1')
        self.assertIn('sec_1', view.messages[2].content)
        self.assertIn('登录模块', view.messages[2].content)
        self.assertEqual(view.messages[3].content, '目录里有一个登录模块')

        self.assertEqual(len(self.llm.requests), 2)
        second = self.llm.requests[1]
        self.assert_history_closed(second)
        assistant_index = next(
            index
            for index, message in enumerate(second.messages)
            if message.role == 'assistant'
        )
        self.assertEqual(
            second.messages[assistant_index].tool_calls[0].call_id, 'call_1'
        )
        tool_message = second.messages[assistant_index + 1]
        self.assertEqual(tool_message.role, 'tool')
        self.assertEqual(tool_message.tool_call_id, 'call_1')
        self.assertIn('sec_1', tool_message.content)


# ---------------------------------------------------------------------------
# 3/4/5/6：写工具拦截、审批与丢弃
# ---------------------------------------------------------------------------
class OperationApprovalTest(AgentServiceTest):
    def test_write_tool_is_intercepted_as_pending_operation(self) -> None:
        view, events = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )

        self.assertEqual(view.status, 'awaiting_op')
        self.assertEqual([m.role for m in view.messages], ['user', 'assistant'])
        self.assertEqual(view.messages[1].tool_calls[0].call_id, 'call_1')
        created = [
            event for event in events if isinstance(event, OperationCreated)
        ]
        self.assertEqual(len(created), 1)
        pending = created[0].operation
        self.assertEqual(pending.kind, 'create_section')
        self.assertEqual(pending.status, 'pending')
        self.assertEqual(
            pending.payload, {'parent_id': None, 'name': '登录模块'}
        )
        operation = self.load_operation(pending.operation_id)
        self.assertEqual(operation.tool_call_id, 'call_1')
        # 拦截阶段还没有工具回执，也没有触碰用例库
        self.assertEqual([m for m in view.messages if m.role == 'tool'], [])
        self.assertEqual(self.writer.calls, [])
        self.assertEqual(
            events[-1],
            TurnDone(
                session_id=view.session_id,
                status='awaiting_op',
                pending_operation_ids=(pending.operation_id,),
            ),
        )

    def test_approve_writes_library_and_closes_tool_call(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        operation_id = awaiting.operations[0].operation_id
        self.llm.add({'deltas': ['已创建'], 'text': '目录已创建。'})

        view = self.resolve_one(operation_id)

        self.assertEqual(
            self.writer.calls,
            [('create_section', ACTOR, PROJECT_ID, None, '登录模块')],
        )
        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations[0].status, 'approved')
        self.assertEqual(view.operations[0].result, {'node_id': 'sec_new'})
        tools = [m for m in view.messages if m.role == 'tool']
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].tool_call_id, 'call_1')
        self.assertIn('sec_new', tools[0].content)
        self.assertIn('approved', tools[0].content)
        # 审批后自动续跑：历史里追加 continuation 的 assistant 回复，且没有
        # 新的 user 消息。
        self.assertEqual(view.messages[-1].role, 'assistant')
        self.assertEqual(view.messages[-1].content, '目录已创建。')
        self.assertEqual(
            [m.role for m in view.messages],
            ['user', 'assistant', 'tool', 'assistant'],
        )
        self.assertEqual(len(self.llm.requests), 2)
        continuation = self.llm.requests[1]
        self.assertEqual(
            [m.role for m in continuation.messages],
            ['system', 'user', 'assistant', 'tool'],
        )

    def test_approve_business_conflict_discards_with_readable_error(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        operation_id = awaiting.operations[0].operation_id
        self.writer.error = ToolFailure(
            'NODE_DELETED', '目标目录在等待审批期间被删除'
        )
        self.llm.add({'deltas': ['目标已不存在'], 'text': '目标目录已不存在。'})

        view = self.resolve_one(operation_id)

        operation = view.operations[0]
        self.assertEqual(operation.status, 'discarded')
        self.assertEqual(operation.error_code, 'NODE_DELETED')
        self.assertEqual(
            operation.error_message, '目标目录在等待审批期间被删除'
        )
        self.assertIsNone(operation.result)
        self.assertEqual(view.status, 'idle')
        tool = [m for m in view.messages if m.role == 'tool'][-1]
        self.assertEqual(tool.tool_call_id, 'call_1')
        self.assertIn('NODE_DELETED', tool.content)
        self.assertIn('目标目录在等待审批期间被删除', tool.content)
        # 业务冲突发生在真实写库时，写端口确实被调用过
        self.assertEqual(
            self.writer.calls,
            [('create_section', ACTOR, PROJECT_ID, None, '登录模块')],
        )

    def test_discard_writes_rejected_receipt_without_writer(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        operation_id = awaiting.operations[0].operation_id
        self.llm.add({'deltas': ['好的'], 'text': '已放弃。'})

        view = self.resolve_one(operation_id, 'discard')

        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations[0].status, 'discarded')
        self.assertIsNone(view.operations[0].error_code)
        receipts = [m for m in view.messages if m.role == 'tool']
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0].content, 'rejected by user')
        self.assertEqual(receipts[0].tool_call_id, 'call_1')
        self.assertEqual(view.messages[-1].content, '已放弃。')
        self.assertEqual(self.writer.calls, [])

    def test_multiple_write_tools_keep_session_awaiting_until_last_decision(
        self,
    ) -> None:
        view, _ = self.start_awaiting_write(
            tool_call('call_a', 'create_section', '{"name": "登录模块"}'),
            tool_call(
                'call_b',
                'add_testpoint',
                '{"section_id": "sec_1", "proj_ver": "v0.1", '
                '"name": "登录成功", "description": "登录后返回令牌"}',
            ),
        )
        self.assertEqual(len(view.operations), 2)
        by_kind = {op.kind: op for op in view.operations}
        self.assertEqual(by_kind['create_section'].status, 'pending')
        self.assertEqual(by_kind['add_testpoint'].status, 'pending')

        first = self.resolve_one(by_kind['create_section'].operation_id,)
        self.assertEqual(first.status, 'awaiting_op')
        self.assertEqual(
            self.writer.calls,
            [('create_section', ACTOR, PROJECT_ID, None, '登录模块')],
        )
        self.assertEqual(
            {op.kind: op.status for op in first.operations},
            {'create_section': 'approved', 'add_testpoint': 'pending'},
        )

        self.llm.add({'deltas': ['完成'], 'text': '两条操作都已处理。'})
        second = self.resolve_one(by_kind['add_testpoint'].operation_id,)
        self.assertEqual(second.status, 'idle')
        self.assertEqual(
            {op.kind: op.status for op in second.operations},
            {'create_section': 'approved', 'add_testpoint': 'approved'},
        )
        self.assertEqual(
            self.writer.calls[-1],
            (
                'add_testpoint',
                ACTOR,
                PROJECT_ID,
                'sec_1',
                '登录成功',
                'v0.1',
                '登录后返回令牌',
            ),
        )

    def test_mixed_read_and_write_calls_execute_reads_before_intercept(
        self,
    ) -> None:
        self.library.section_tree[None] = (
            SectionNode(
                node_type='section',
                node_id='sec_1',
                parent_id=None,
                name='登录模块',
            ),
        )
        view, events = self.start_awaiting_write(
            tool_call('read_1', 'get_section_tree', '{}'),
            tool_call('write_1', 'create_section', '{"name": "登录模块"}'),
        )

        notices = [event for event in events if isinstance(event, ToolCallNotice)]
        self.assertEqual([notice.tool_call_id for notice in notices], ['read_1'])
        self.assertEqual(
            [m.role for m in view.messages], ['user', 'assistant', 'tool']
        )
        self.assertIn('sec_1', view.messages[2].content)
        self.assertEqual(view.status, 'awaiting_op')
        self.assertEqual(len(view.operations), 1)
        operation = self.load_operation(view.operations[0].operation_id)
        self.assertEqual(operation.kind, 'create_section')
        self.assertEqual(operation.tool_call_id, 'write_1')
        self.assertEqual(self.writer.calls, [])

    def test_operation_decisions_reject_invalid_state(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        operation_id = awaiting.operations[0].operation_id

        with self.assertRaises(OperationNotFound):
            self.resolve_one('op_missing', session_id=awaiting.session_id)
        # 决议入口先校验会话归属，其他操作者看到的是会话不存在。
        with self.assertRaises(SessionNotFound):
            self.resolve_one(operation_id, actor_id=OTHER_ACTOR)
        self.assertEqual(self.writer.calls, [])

        self.llm.add({'deltas': ['完成'], 'text': '完成。'})
        approved = self.resolve_one(operation_id)
        self.assertEqual(approved.status, 'idle')
        with self.assertRaises(OperationNotPending):
            self.resolve_one(operation_id)
        with self.assertRaises(OperationNotPending):
            self.resolve_one(operation_id, 'discard')


# ---------------------------------------------------------------------------
# 8：新 Chat 作废挂起操作
# ---------------------------------------------------------------------------
class ChatInvalidatesPendingTest(AgentServiceTest):
    def test_chat_discards_pending_operations_and_keeps_history_valid(
        self,
    ) -> None:
        self.llm.add(
            tool_script(tool_call('call_1', 'create_section', '{"name": "登录模块"}'))
        )
        turn, _ = self.run_start_stream(prompt='建个目录')
        first = self.session_view(turn.session_id)
        self.assertEqual(first.status, 'awaiting_op')
        operation_id = first.operations[0].operation_id

        self.llm.add({'deltas': ['好的'], 'text': '我们先聊别的'})
        view = self.app.chat(
            Chat(
                actor_id=ACTOR,
                session_id=turn.session_id,
                prompt='算了，先聊聊别的',
            )
        )

        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations[0].status, 'discarded')
        self.assertEqual(
            [m.role for m in view.messages],
            ['user', 'assistant', 'tool', 'user', 'assistant'],
        )
        self.assertEqual(view.messages[2].content, 'rejected by user')
        self.assertEqual(view.messages[2].tool_call_id, 'call_1')
        self.assertEqual(view.messages[3].content, '算了，先聊聊别的')
        self.assertEqual(
            self.load_operation(operation_id).status, 'discarded'
        )

        second = self.llm.requests[1]
        self.assert_history_closed(second)
        user_contents = [
            message.content for message in second.messages if message.role == 'user'
        ]
        self.assertIn('建个目录', user_contents)
        self.assertIn('算了，先聊聊别的', user_contents)

    def test_approved_receipt_keeps_history_valid_for_next_chat(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        operation_id = awaiting.operations[0].operation_id
        self.llm.add({'deltas': ['已创建'], 'text': '目录已创建。'})
        approved = self.resolve_one(operation_id)
        self.assertEqual(approved.status, 'idle')
        self.assertEqual(approved.messages[-1].content, '目录已创建。')

        self.llm.add({'deltas': ['好的'], 'text': '继续吧'})
        view = self.app.chat(
            Chat(actor_id=ACTOR, session_id=approved.session_id, prompt='继续')
        )

        request = self.llm.requests[2]
        self.assert_history_closed(request)
        self.assertEqual(
            [message.role for message in request.messages],
            ['system', 'user', 'assistant', 'tool', 'assistant', 'user'],
        )
        receipt = request.messages[3]
        self.assertEqual(receipt.tool_call_id, 'call_1')
        self.assertIn('approved', receipt.content)
        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations[0].status, 'approved')


# ---------------------------------------------------------------------------
# 9：会话忙
# ---------------------------------------------------------------------------
class SessionBusyTest(AgentServiceTest):
    def test_running_session_rejects_chat_and_operation_decisions(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        operation_id = awaiting.operations[0].operation_id
        self.force_status(awaiting.session_id, 'running')

        with self.assertRaises(SessionBusy):
            self.app.chat(
                Chat(
                    actor_id=ACTOR,
                    session_id=awaiting.session_id,
                    prompt='继续',
                )
            )
        with self.assertRaises(SessionBusy):
            self.resolve_one(operation_id)
        with self.assertRaises(SessionBusy):
            self.resolve_one(operation_id, 'discard')

        self.assertEqual(self.writer.calls, [])
        self.assertEqual(len(self.llm.requests), 1)
        reloaded = self.session_view(awaiting.session_id)
        self.assertEqual(reloaded.status, 'running')
        self.assertEqual(len(reloaded.messages), 2)
        self.assertEqual(reloaded.operations[0].status, 'pending')


# ---------------------------------------------------------------------------
# 10：最大步数
# ---------------------------------------------------------------------------
class MaxStepsTest(AgentServiceTest):
    def test_max_steps_appends_limit_message(self) -> None:
        self._build_app(settings=AgentSettings(max_steps=2))
        self.library.section_tree[None] = ()
        self.llm.add(
            tool_script(tool_call('call_1', 'get_section_tree', '{}')),
            tool_script(tool_call('call_2', 'get_section_tree', '{}')),
        )
        turn, events = self.run_start_stream()

        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual(
            [m.role for m in view.messages],
            ['user', 'assistant', 'tool', 'assistant', 'tool', 'assistant'],
        )
        self.assertIn('已达到本轮最大推理步数', view.messages[-1].content)
        self.assertEqual(view.messages[-1].content, MAX_STEPS_MESSAGE)
        self.assertIn(MessageDelta(delta=MAX_STEPS_MESSAGE), events)
        self.assertEqual(events[-1].status, 'idle')
        self.assertEqual(len(self.llm.requests), 2)


# ---------------------------------------------------------------------------
# 11：模型故障
# ---------------------------------------------------------------------------
class LLMFailureTest(AgentServiceTest):
    def test_model_failure_returns_idle_and_fails_turn(self) -> None:
        self._build_app(
            llm=FailingLLM(
                LLMProviderError('upstream model request timed out')
            )
        )
        turn, events = self.run_start_stream()

        self.assertEqual(events[0].status, 'running')
        self.assertIn(MessageDelta(delta='正在读取上下文'), events)
        self.assertIsInstance(events[-1], TurnFailed)
        self.assertEqual(events[-1].code, 'LLM_PROVIDER_ERROR')
        self.assertEqual(
            events[-1].message, 'upstream model request timed out'
        )
        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual([m.role for m in view.messages], ['user'])

        with self.assertRaises(LLMProviderError) as raised:
            self.app.start_session(
                StartSession(
                    actor_id=ACTOR, project_id=PROJECT_ID, prompt='再来一次'
                )
            )
        self.assertEqual(raised.exception.message, 'upstream model request timed out')
        sessions = self.app.list_sessions(
            ListSessions(actor_id=ACTOR, project_id=PROJECT_ID)
        )
        self.assertEqual(len(sessions), 2)
        self.assertEqual({summary.status for summary in sessions}, {'idle'})


# ---------------------------------------------------------------------------
# 12：上下文引用
# ---------------------------------------------------------------------------
def revision_detail(
    testpoint_id: str,
    *,
    name: str = '测试点',
    description: str = '描述',
    revision_ver: int = 1,
    proj_ver: str = 'v0.1',
    status: str = 'draft',
) -> RevisionDetail:
    return RevisionDetail(
        testpoint_id=testpoint_id,
        project_id=PROJECT_ID,
        revision_ver=revision_ver,
        name=name,
        description=description,
        implementation=None,
        proj_ver=proj_ver,
        status=status,
        testpoint_deleted=False,
    )


class ContextReferenceTest(AgentServiceTest):
    def test_testpoint_reference_is_hydrated_into_model_context(self) -> None:
        self.library.latest['tp_1'] = revision_detail(
            'tp_1', name='登录成功返回令牌', description='登录后返回合法令牌'
        )
        reference = ContextReference(kind='testpoint', target_id='tp_1')
        self.llm.add({'deltas': ['收到'], 'text': '已了解这个测试点'})

        view = self.app.start_session(
            StartSession(
                actor_id=ACTOR,
                project_id=PROJECT_ID,
                prompt='分析这个测试点',
                references=[reference],
            )
        )

        # 存储态只有原始 prompt 与引用标识
        self.assertEqual(view.messages[0].content, '分析这个测试点')
        self.assertEqual(view.messages[0].references, (reference,))
        self.assertNotIn('登录后返回合法令牌', view.messages[0].content)

        # 模型态由只读端口实时展开
        request = self.llm.requests[0]
        hydrated = [
            message
            for message in request.messages
            if message.role == 'user' and '</references>' in message.content
        ]
        self.assertEqual(len(hydrated), 1)
        self.assertIn('登录成功返回令牌', hydrated[0].content)
        self.assertIn('登录后返回合法令牌', hydrated[0].content)
        self.assertIn('testpoint_id: tp_1', hydrated[0].content)

    def test_missing_reference_aborts_before_session_creation(self) -> None:
        reference = ContextReference(kind='testpoint', target_id='tp_missing')
        with self.assertRaises(MissingTestpointError) as raised:
            self.app.start_session(
                StartSession(
                    actor_id=ACTOR,
                    project_id=PROJECT_ID,
                    prompt='分析这个测试点',
                    references=[reference],
                )
            )
        self.assertEqual(raised.exception.testpoint_id, 'tp_missing')
        self.assertEqual(self.llm.requests, [])
        self.assertEqual(
            self.app.list_sessions(
                ListSessions(actor_id=ACTOR, project_id=PROJECT_ID)
            ),
            [],
        )

    def test_batched_references_inline_summary_table_only(self) -> None:
        self._build_app(settings=AgentSettings(inline_reference_limit=1))
        self.library.latest['tp_1'] = revision_detail(
            'tp_1', name='登录成功', description='DESC_ONE_MUST_NOT_LEAK'
        )
        self.library.latest['tp_2'] = revision_detail(
            'tp_2', name='登录失败', description='DESC_TWO_MUST_NOT_LEAK'
        )
        references = [
            ContextReference(kind='testpoint', target_id='tp_1'),
            ContextReference(kind='testpoint', target_id='tp_2'),
        ]
        self.llm.add({'text': '收到'})
        self.app.start_session(
            StartSession(
                actor_id=ACTOR,
                project_id=PROJECT_ID,
                prompt='分析这两个测试点',
                references=references,
            )
        )

        request = self.llm.requests[0]
        contents = [message.content for message in request.messages]
        hydrated = next(
            content for content in contents if '## 批量引用摘要' in content
        )
        self.assertIn('tp_1', hydrated)
        self.assertIn('登录成功', hydrated)
        self.assertIn('tp_2', hydrated)
        self.assertIn('登录失败', hydrated)
        for content in contents:
            self.assertNotIn('DESC_ONE_MUST_NOT_LEAK', content)
            self.assertNotIn('DESC_TWO_MUST_NOT_LEAK', content)


# ---------------------------------------------------------------------------
# 13：写工具参数错误
# ---------------------------------------------------------------------------
class InvalidToolArgumentsTest(AgentServiceTest):
    def test_invalid_write_arguments_do_not_create_operation(self) -> None:
        self.llm.add(
            tool_script(tool_call('call_1', 'create_section', '{"name": ')),
            {'deltas': ['重新'], 'text': '参数格式有问题，我调整一下'},
        )
        turn, events = self.run_start_stream()

        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations, ())
        self.assertEqual(
            [m.role for m in view.messages],
            ['user', 'assistant', 'tool', 'assistant'],
        )
        self.assertEqual(view.messages[2].tool_call_id, 'call_1')
        self.assertIn('INVALID_ARGUMENT', view.messages[2].content)
        self.assertEqual(self.writer.calls, [])
        self.assertEqual(events[-1].status, 'idle')
        self.assertEqual(len(self.llm.requests), 2)
        self.assert_history_closed(self.llm.requests[1])

    def test_unknown_tool_is_reported_and_loop_continues(self) -> None:
        self.llm.add(
            tool_script(tool_call('call_1', 'delete_everything', '{}')),
            {'deltas': ['重新'], 'text': '没有这个工具，我换一种方式'},
        )
        turn, _ = self.run_start_stream()

        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual(
            [m.role for m in view.messages],
            ['user', 'assistant', 'tool', 'assistant'],
        )
        self.assertEqual(view.messages[2].tool_call_id, 'call_1')
        self.assertIn('UNKNOWN_TOOL', view.messages[2].content)
        self.assert_history_closed(self.llm.requests[1])


# ---------------------------------------------------------------------------
# 14/15：归属与入参
# ---------------------------------------------------------------------------
class SessionAccessAndArgumentsTest(AgentServiceTest):
    def test_sessions_are_scoped_to_owner(self) -> None:
        self.llm.add({'text': '好的'})
        view = self.app.start_session(
            StartSession(actor_id=ACTOR, project_id=PROJECT_ID, prompt='你好')
        )

        with self.assertRaises(SessionNotFound):
            self.app.get_session(
                GetSession(
                    actor_id=OTHER_ACTOR, session_id=view.session_id
                )
            )
        self.assertEqual(
            self.app.list_sessions(
                ListSessions(actor_id=OTHER_ACTOR, project_id=PROJECT_ID)
            ),
            [],
        )
        self.assertEqual(
            len(
                self.app.list_sessions(
                    ListSessions(actor_id=ACTOR, project_id=PROJECT_ID)
                )
            ),
            1,
        )

    def test_unknown_project_is_rejected_before_any_work(self) -> None:
        with self.assertRaises(ProjectNotFound):
            self.app.start_session(
                StartSession(
                    actor_id=ACTOR,
                    project_id='proj_missing',
                    prompt='你好',
                )
            )
        self.assertEqual(self.llm.requests, [])
        self.assertEqual(
            self.app.list_sessions(
                ListSessions(actor_id=ACTOR, project_id=PROJECT_ID)
            ),
            [],
        )

    def test_empty_arguments_are_rejected(self) -> None:
        cases = (
            StartSession(actor_id='', project_id=PROJECT_ID, prompt='你好'),
            StartSession(actor_id='   ', project_id=PROJECT_ID, prompt='你好'),
            StartSession(actor_id=ACTOR, project_id=PROJECT_ID, prompt='  '),
        )
        for command in cases:
            with (
                self.subTest(command=command),
                self.assertRaises(InvalidArgument),
            ):
                self.app.start_session(command)
        self.assertEqual(self.llm.requests, [])
        self.assertEqual(
            self.app.list_sessions(
                ListSessions(actor_id=ACTOR, project_id=PROJECT_ID)
            ),
            [],
        )

        self.llm.add({'text': '好的'})
        view = self.app.start_session(
            StartSession(actor_id=ACTOR, project_id=PROJECT_ID, prompt='你好')
        )
        with self.assertRaises(InvalidArgument):
            self.app.chat(
                Chat(
                    actor_id=ACTOR,
                    session_id=view.session_id,
                    prompt='   ',
                )
            )
        with self.assertRaises(InvalidArgument):
            self.resolve_one(
                'op_1', actor_id='', session_id=view.session_id
            )
        with self.assertRaises(InvalidArgument):
            self.resolve_one(
                'op_1', 'discard', actor_id='', session_id=view.session_id
            )



# ---------------------------------------------------------------------------
# 12：流中断与并发决议（FCIS 重构时补的回归）
# ---------------------------------------------------------------------------
import threading


class BlockingWriter(FakeWriter):
    '''create_section 卡住，模拟审批写库期间收到并发请求。'''

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def create_section(
        self,
        actor_id: str,
        project_id: str,
        parent_id: str | None,
        name: str,
    ) -> dict[str, Any]:
        self.entered.set()
        self.release.wait(timeout=5)
        return super().create_section(actor_id, project_id, parent_id, name)


class InterruptedTurnTest(AgentServiceTest):
    def test_closed_stream_returns_session_to_idle(self) -> None:
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='会中断的一轮'
            )
        )
        iterator = turn.events
        self.assertIsInstance(next(iterator), SessionStarted)
        iterator.close()

        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual([m.role for m in view.messages], ['user'])

        self.llm.add({'deltas': ['继续'], 'text': '继续'})
        continued = self.app.chat(
            Chat(
                actor_id=ACTOR,
                session_id=turn.session_id,
                prompt='继续',
            )
        )
        self.assertEqual(continued.status, 'idle')

    def test_startup_recovery_resets_stale_running_session(self) -> None:
        view, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "A"}')
        )
        self.force_status(view.session_id, 'running')

        self.store.recover_interrupted()

        self.assertEqual(self.current_session_status(), 'awaiting_op')


class ApprovalConcurrencyTest(AgentServiceTest):
    def test_discard_during_approval_is_rejected(self) -> None:
        self.writer = BlockingWriter()
        self._build_app(llm=self.llm)
        view, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "并发目录"}')
        )
        operation_id = view.operations[0].operation_id
        self.llm.add({'deltas': ['完成'], 'text': '完成。'})
        errors: list[Exception] = []

        def approve() -> None:
            try:
                self.resolve_one(operation_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=approve)
        thread.start()
        self.assertTrue(self.writer.entered.wait(timeout=5))

        with self.assertRaises(SessionBusy):
            self.resolve_one(operation_id, 'discard')
        self.writer.release.set()
        thread.join(timeout=5)

        self.assertEqual(errors, [])
        self.assertEqual(len(self.writer.calls), 1)
        final = self.session_view(view.session_id)
        self.assertEqual(final.operations[0].status, 'approved')


# ---------------------------------------------------------------------------
# 13：收尾事务失败必须上报 error，而不是 done
# ---------------------------------------------------------------------------
from unittest.mock import patch


class FinalizeFailureTest(AgentServiceTest):
    def test_finalize_failure_emits_error_not_done(self) -> None:
        self.llm.add({'deltas': ['回复'], 'text': '回复'})
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='收尾失败'
            )
        )
        with patch.object(
            AgentStore,
            'complete_turn',
            side_effect=RuntimeError('模拟收尾落库失败'),
        ):
            events = list(turn.events)

        self.assertIsInstance(events[-1], TurnFailed)
        self.assertEqual(
            [event for event in events if isinstance(event, TurnDone)], []
        )


class ApprovalContinuationTest(AgentServiceTest):
    def test_continuation_can_intercept_another_write(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        first_id = awaiting.operations[0].operation_id
        # 审批后的续跑里模型继续调用另一个写工具，应再次挂起等待审批。
        self.llm.add(
            tool_script(
                tool_call(
                    'call_2',
                    'add_testpoint',
                    '{"section_id": "sec_new", "proj_ver": "v0.1", '
                    '"name": "登录成功", "description": "返回令牌"}',
                )
            )
        )
        after_first = self.resolve_one(first_id)
        self.assertEqual(after_first.status, 'awaiting_op')
        self.assertEqual(
            [operation.status for operation in after_first.operations],
            ['approved', 'pending'],
        )
        second_id = after_first.operations[1].operation_id

        self.llm.add({'deltas': ['完成'], 'text': '都处理完了。'})
        final = self.resolve_one(second_id)
        self.assertEqual(final.status, 'idle')
        self.assertEqual(
            [operation.status for operation in final.operations],
            ['approved', 'approved'],
        )
        self.assertEqual(final.messages[-1].content, '都处理完了。')


class StabilityAndRecoveryTest(AgentServiceTest):
    def test_abort_turn_closes_intercepted_write_tool_call(self) -> None:
        self.llm.add(
            tool_script(
                tool_call('call_w', 'create_section', '{"name": "登录模块"}')
            )
        )
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='建个目录'
            )
        )
        gen = turn.events
        for event in gen:
            if isinstance(event, OperationCreated):
                gen.close()
                break

        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertEqual(view.operations, ())
        tools = [m for m in view.messages if m.role == 'tool']
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].tool_call_id, 'call_w')
        self.assertIn('TURN_ABORTED', tools[0].content)

    def test_unexpected_read_and_write_tool_errors_do_not_crash(self) -> None:
        self.llm.add(
            tool_script(tool_call('read_1', 'get_section_tree', '{}')),
            {'deltas': ['已恢复'], 'text': '读工具报错已处理'},
        )
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='查目录'
            )
        )
        with patch.object(
            self.library,
            'get_section_tree',
            side_effect=RuntimeError('boom read'),
        ):
            list(turn.events)
        view = self.session_view(turn.session_id)
        self.assertEqual(view.status, 'idle')
        self.assertIn('INTERNAL_TOOL_ERROR', view.messages[2].content)
        self.assertIn('boom read', view.messages[2].content)

        awaiting, _ = self.start_awaiting_write(
            tool_call('write_1', 'create_section', '{"name": "登录模块"}')
        )
        op_id = awaiting.operations[0].operation_id
        self.llm.add({'deltas': ['知道了'], 'text': '写工具报错已处理'})
        with patch.object(
            self.writer,
            'create_section',
            side_effect=RuntimeError('boom write'),
        ):
            resolved = self.resolve_one(op_id)
        self.assertEqual(resolved.status, 'idle')
        self.assertEqual(resolved.operations[0].status, 'discarded')
        self.assertEqual(resolved.operations[0].error_code, 'INTERNAL_TOOL_ERROR')
        self.assertIn('boom write', resolved.operations[0].error_message or '')

    def test_recover_interrupted_preserves_awaiting_op(self) -> None:
        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        self.force_status(awaiting.session_id, 'running')
        self.llm.add({'deltas': ['ok'], 'text': 'ok'})
        idle_view = self.app.start_session(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='普通会话'
            )
        )
        self.force_status(idle_view.session_id, 'running')

        recovered_sessions, _ = self.store.recover_interrupted()
        self.assertEqual(recovered_sessions, 2)
        self.assertEqual(
            self.session_view(awaiting.session_id).status, 'awaiting_op'
        )
        self.assertEqual(self.session_view(idle_view.session_id).status, 'idle')

    def test_cancel_session_unlocks_and_signals_active_turn(self) -> None:
        from stsd.agent.command import CancelSession

        awaiting, _ = self.start_awaiting_write(
            tool_call('call_1', 'create_section', '{"name": "登录模块"}')
        )
        self.force_status(awaiting.session_id, 'running')
        unlocked = self.app.cancel_session(
            CancelSession(actor_id=ACTOR, session_id=awaiting.session_id)
        )
        self.assertEqual(unlocked.status, 'awaiting_op')

        started = threading.Event()
        release = threading.Event()

        class BlockingLLM:
            def stream(self, request):
                started.set()
                release.wait(timeout=5)
                yield LLMTextDelta(delta='late chunk')
                yield LLMCompleted(text='late chunk', tool_calls=())

        self._build_app(llm=BlockingLLM())
        turn = self.app.start_session_stream(
            StartSession(
                actor_id=ACTOR, project_id=PROJECT_ID, prompt='阻塞'
            )
        )
        events: list[object] = []

        def consume() -> None:
            events.extend(turn.events)

        worker = threading.Thread(target=consume)
        worker.start()
        self.assertTrue(started.wait(timeout=5))
        cancelled = self.app.cancel_session(
            CancelSession(actor_id=ACTOR, session_id=turn.session_id)
        )
        self.assertEqual(cancelled.status, 'idle')
        release.set()
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.session_view(turn.session_id).status, 'idle')
        self.assertIsInstance(events[-1], TurnFailed)


if __name__ == '__main__':
    unittest.main()
