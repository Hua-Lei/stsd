'''上下文装配与三层模型上下文。

``ContextAssembler`` 在调用模型前拼装三层上下文：

1. 平台静态规范（``SYSTEM_PROMPT``，含实现声明契约的硬性约束）；
2. 项目顶层环境快照（项目、版本列表、根目录一级节点）；
3. 会话历史与当轮 ``references`` 的按需展开——存储态只保留引用 ID，模型态
   才通过只读端口拉取实体快照。引用不存在或跨项目在开启流之前抛错。

渲染与批量阈值判断是纯函数；``ContextAssembler`` 只负责去端口取数据。
'''

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from stsd.agent.deps import AgentDeps
from stsd.agent.errors import (
    InvalidArgument,
    ProjectNotFound,
    ProjectVersionNotFound,
    RevisionNotFound,
    RunNotFound,
    SectionNotFound,
    TestPointNotFound,
)
from stsd.agent.formatting import truncate_text
from stsd.agent.ports import LLMMessage, LLMToolCall
from stsd.agent.records import (
    ProjectDocument,
    ProjectInfo,
    RevisionDetail,
    RunDetail,
    SectionNode,
)
from stsd.agent.state import ContextKind, ContextReference, Message, SessionState

SYSTEM_PROMPT = '''\
你是 STSD 平台的测试用例 Agent，在一个项目内协助用户规划、修订测试点并编写实现。

职责边界：
- 只读工具（项目版本、文档、用例树、测试点与实现、运行记录，以及可用时的 run_trial）直接执行，结果会作为工具消息返回给你。
- 写工具（create_section、add_testpoint、revise_testpoint、set_implementation、create_task、add_task_items）不会立即执行：系统把它们拦截成待审批操作，用户同意后才写入。不要声称已经写入，要告诉用户等待审批。
- create_task 在指定项目版本下创建草稿任务，回执里给出 task_id；add_task_items 把测试点加入这个草稿任务，items 的每一项都必须给出已冻结修订的 revision_ver（修订钉选），不能引用草稿修订。
- project_id 由系统绑定在当前会话上，不要猜测、也不要引用其他项目的标识；引用实体时使用工具返回的真实 ID，不确定就先读。
- create_section 的 parent_id 是父目录 ID；创建根目录时省略该字段或传 JSON null，不要传字符串 "null"。
- 用户消息里可能附带结构化引用，其展开内容会在当轮上下文块中给出。

实现声明契约（docs/contracts/implementation-spec.md）：
- 当前只有 pytest 平台，implementation.kind 必须是 "pytest"。
- set_implementation 只需给出 kind（缺省 pytest）、requirements 与 runtime_spec；source 由系统按 files 自动生成内容哈希，inputs 缺省为 ["base_url"]，不需要自己计算。
- runtime_spec.main_file 必须在 files 里；requirements 是 python_version 与 pip 依赖行。
- 实现从环境变量 STSD_BASE_URL 读取被测地址，不要把地址写进代码。
- 实现挂在草稿修订上，用 set_implementation 整包替换；形状由系统在审批时校验。

回答用中文，给出可执行的下一步；涉及写操作时说明将要创建或修改什么。'''

_REFERENCE_TITLES: Mapping[ContextKind, str] = {
    'project_version': '项目版本',
    'section': '目录',
    'testpoint': '测试点',
    'testpoint_revision': '测试点修订',
    'task_run': '任务执行记录',
}

TESTPOINT_KINDS: frozenset[ContextKind] = frozenset(
    {'testpoint', 'testpoint_revision'}
)


@dataclass(frozen=True)
class PreparedContext:
    '''一轮对话开始前取好的环境快照与引用展开文本。'''

    ambient: str = ''
    hydrated: str = ''


@dataclass(frozen=True)
class ReferenceData:
    '''一条引用在“已取到实体”之后的可渲染数据。'''

    reference: ContextReference
    body: str = ''
    summary: tuple[str, str, int, str] | None = None


class ContextAssembler:
    '''读取项目环境与引用实体，产出三轮上下文；取数失败在开流前抛出。'''

    def __init__(self, deps: AgentDeps) -> None:
        self._deps = deps

    def assemble(
        self,
        project_id: str,
        references: tuple[ContextReference, ...],
    ) -> PreparedContext:
        deps = self._deps
        project = deps.projects.get_project(project_id)
        if project is None:
            raise ProjectNotFound(project_id)
        versions = deps.projects.list_versions(project_id)
        root_nodes = deps.library.get_section_tree(project_id, None) or ()
        ambient = ambient_text(project, versions, root_nodes)
        if not references:
            return PreparedContext(ambient=ambient)

        batched = should_batch(
            references, deps.settings.inline_reference_limit
        )
        items = tuple(
            self._load_reference(project_id, reference, batched=batched)
            for reference in references
        )
        hydrated = reference_context(
            items, deps.settings.inline_reference_limit
        )
        return PreparedContext(ambient=ambient, hydrated=hydrated)

    def _load_reference(
        self,
        project_id: str,
        reference: ContextReference,
        *,
        batched: bool,
    ) -> ReferenceData:
        deps = self._deps
        kind = reference.kind
        target_id = reference.target_id
        if kind == 'project_version':
            documents = deps.projects.get_version_docs(
                project_id, target_id
            )
            if documents is None:
                raise ProjectVersionNotFound(project_id, target_id)
            return ReferenceData(
                reference=reference,
                body=render_version_docs(
                    documents, limit=deps.settings.docs_char_limit
                ),
            )
        if kind == 'section':
            path = deps.library.find_section_path(project_id, target_id)
            if path is None:
                raise SectionNotFound(target_id)
            children = deps.library.get_section_tree(
                project_id, target_id
            )
            if children is None:
                raise SectionNotFound(target_id)
            return ReferenceData(
                reference=reference, body=render_section(path, children)
            )
        if kind == 'testpoint':
            detail = deps.library.get_testpoint_latest(
                project_id, target_id
            )
            if detail is None:
                raise TestPointNotFound(target_id)
            if batched:
                return ReferenceData(
                    reference=reference, summary=summary_of(detail)
                )
            return ReferenceData(
                reference=reference, body=render_revision(detail)
            )
        if kind == 'testpoint_revision':
            revision_ver = reference.revision_ver
            if revision_ver is None:  # pragma: no cover - 状态对象已校验
                raise InvalidArgument(
                    'testpoint_revision reference requires revision_ver'
                )
            detail = deps.library.get_testpoint_detail(
                project_id, target_id, revision_ver
            )
            if detail is None:
                raise RevisionNotFound(target_id, revision_ver)
            if batched:
                return ReferenceData(
                    reference=reference, summary=summary_of(detail)
                )
            return ReferenceData(
                reference=reference,
                body=self._revision_body(project_id, detail),
            )
        run = deps.runs.get_run(project_id, target_id)
        if run is None:
            raise RunNotFound(target_id)
        return ReferenceData(
            reference=reference,
            body=render_run(
                run, output_limit=deps.settings.tool_output_char_limit
            ),
        )

    def _revision_body(
        self, project_id: str, detail: RevisionDetail
    ) -> str:
        deps = self._deps
        parts = [render_revision(detail)]
        files = deps.library.get_implementation_files(
            detail.testpoint_id, detail.revision_ver
        )
        if files is None:
            parts.append(
                '实现文件:（该修订尚无实现）'
                if detail.implementation is None
                else '实现文件:（声明存在但文件不可读）'
            )
        else:
            parts.append(
                render_implementation_files(
                    files, limit=deps.settings.docs_char_limit
                )
            )
        documents = deps.projects.get_version_docs(
            project_id, detail.proj_ver
        )
        if documents is None:
            parts.append(f'接口文档:（项目版本 {detail.proj_ver} 不可读）')
        else:
            openapi = [
                document
                for document in documents
                if document.kind == 'openapi'
            ]
            parts.append(
                render_openapi(
                    openapi,
                    proj_ver=detail.proj_ver,
                    limit=deps.settings.docs_char_limit,
                )
            )
        return '\n'.join(parts)


# ---------------------------------------------------------------------------
# 环境快照
# ---------------------------------------------------------------------------
def ambient_text(
    project: ProjectInfo,
    versions: Sequence[str],
    root_nodes: Sequence[SectionNode],
) -> str:
    lines = [
        '## 项目环境快照',
        f'- project_id: {project.project_id}',
        f'- 项目名称: {project.name}',
        '- 已注册项目版本: '
        + (', '.join(versions) if versions else '（暂无版本）'),
    ]
    if root_nodes:
        lines.append('- 根目录一级节点:')
        lines.extend(f'  {tree_line(node)}' for node in root_nodes)
    else:
        lines.append('- 根目录一级节点:（暂无）')
    return '\n'.join(lines)


def tree_line(node: SectionNode) -> str:
    if node.node_type == 'section':
        return f'目录 {node.node_id}: {node.name}'
    frozen = (
        f'，最新冻结修订 v{node.latest_frozen_revision_ver}'
        if node.latest_frozen_revision_ver is not None
        else '，尚无冻结修订'
    )
    return (
        f'测试点 {node.node_id}: {node.name}（最新修订 '
        f'v{node.latest_revision_ver}，{node.latest_revision_status}{frozen}）'
    )


# ---------------------------------------------------------------------------
# 引用展开
# ---------------------------------------------------------------------------
def should_batch(
    references: Sequence[ContextReference], inline_limit: int
) -> bool:
    '''选中的测试点数量超过阈值时，只内联摘要表。'''

    count = sum(
        1 for reference in references if reference.kind in TESTPOINT_KINDS
    )
    return count > inline_limit


def reference_context(
    items: Sequence[ReferenceData], inline_limit: int
) -> str:
    '''把已取到的引用数据渲染成一段临时上下文。'''

    if not items:
        return ''
    references = [item.reference for item in items]
    batched = should_batch(references, inline_limit)
    parts: list[str] = []
    if batched:
        parts.append(_summary_table(items))
    for item in items:
        if batched and item.reference.kind in TESTPOINT_KINDS:
            continue
        title = _REFERENCE_TITLES[item.reference.kind]
        parts.append(
            f'## 引用：{title} {item.reference.target_id}\n' + item.body
        )
    return '<references>\n' + '\n\n'.join(parts) + '\n</references>'


def _summary_table(items: Sequence[ReferenceData]) -> str:
    lines = [
        '## 批量引用摘要',
        (
            '选中的测试点较多，这里只给出摘要；需要细节时调用 '
            'get_testpoint_detail 或 get_implementation_files。'
        ),
        '| testpoint_id | name | latest_revision_ver | status |',
        '| --- | --- | --- | --- |',
    ]
    for item in items:
        if item.summary is None:
            continue
        testpoint_id, name, revision_ver, status = item.summary
        lines.append(
            f'| {testpoint_id} | {name} | {revision_ver} | {status} |'
        )
    return '\n'.join(lines)


def summary_of(detail: RevisionDetail) -> tuple[str, str, int, str]:
    return (
        detail.testpoint_id,
        detail.name,
        detail.revision_ver,
        detail.status,
    )


def render_version_docs(
    documents: Sequence[ProjectDocument], *, limit: int
) -> str:
    if not documents:
        return '（该版本没有文档）'
    return '\n\n'.join(
        f'[{document.kind}]\n{truncate_text(document.text, limit)}'
        for document in documents
    )


def render_section(
    path: Sequence[str], children: Sequence[SectionNode]
) -> str:
    lines = [f'- 路径: {" / ".join(path)}']
    if children:
        lines.append('- 直接子节点:')
        lines.extend(f'  {tree_line(node)}' for node in children)
    else:
        lines.append('- 直接子节点:（空目录）')
    return '\n'.join(lines)


def render_revision(detail: RevisionDetail) -> str:
    implementation = (
        _json_for_prompt(detail.implementation.to_dict())
        if detail.implementation is not None
        else '（无实现）'
    )
    return '\n'.join(
        [
            f'- testpoint_id: {detail.testpoint_id}',
            f'- 修订: v{detail.revision_ver}',
            f'- 名称: {detail.name}',
            f'- 描述: {detail.description}',
            f'- 项目版本: {detail.proj_ver}',
            f'- 状态: {detail.status}',
            f'- 实现声明: {implementation}',
        ]
    )


def render_implementation_files(
    files: Mapping[str, str], *, limit: int
) -> str:
    if not files:
        return '实现文件:（该修订尚无实现）'
    parts = ['实现文件:']
    for path, content in files.items():
        parts.append(f'```{path}\n{truncate_text(content, limit)}\n```')
    return '\n'.join(parts)


def render_openapi(
    documents: Sequence[ProjectDocument], *, proj_ver: str, limit: int
) -> str:
    if not documents:
        return f'接口文档:（项目版本 {proj_ver} 没有接口文档）'
    return '接口文档:\n' + '\n\n'.join(
        truncate_text(document.text, limit) for document in documents
    )


def render_run(run: RunDetail, *, output_limit: int) -> str:
    lines = [
        f'- run_id: {run.run_id}',
        f'- task_id: {run.task_id}',
        f'- 接收时间: {run.received_at or "（未知）"}',
        '- 统计: '
        + ', '.join(f'{key}={value}' for key, value in run.counts.items()),
    ]
    if not run.results:
        lines.append('- 逐修订结论:（暂无）')
        return '\n'.join(lines)
    lines.append('- 逐修订结论:')
    for result in run.results:
        lines.append(
            f'  - testpoint {result.testpoint_id} v{result.revision_ver}: '
            f'{result.status}，{result.duration_ms:.0f}ms'
        )
        if result.output:
            lines.append(
                '    输出: '
                + truncate_text(result.output, output_limit).replace(
                    '\n', '\n    '
                )
            )
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# 发往模型的消息
# ---------------------------------------------------------------------------
def build_llm_messages(
    state: SessionState, prepared: PreparedContext
) -> list[LLMMessage]:
    '''把会话历史与准备好的上下文拼成模型请求的消息列表。'''

    messages: list[LLMMessage] = [
        LLMMessage(
            role='system',
            content=f'{SYSTEM_PROMPT}\n\n{prepared.ambient}',
        )
    ]
    last_index = len(state.messages) - 1
    for index, message in enumerate(state.messages):
        if message.role == 'user':
            content = message.content
            if message.references:
                labels = ', '.join(
                    _reference_label(reference)
                    for reference in message.references
                )
                content = f'{content}\n\n[引用] {labels}'
            messages.append(LLMMessage(role='user', content=content))
            if index == last_index and prepared.hydrated:
                messages.append(
                    LLMMessage(role='user', content=prepared.hydrated)
                )
        elif message.role == 'assistant':
            messages.append(_assistant_message(message))
        else:
            messages.append(
                LLMMessage(
                    role='tool',
                    content=message.content,
                    tool_call_id=message.tool_call_id,
                )
            )
    return messages


def append_assistant(
    messages: list[LLMMessage], message: Message
) -> None:
    messages.append(_assistant_message(message))


def append_tool_messages(
    messages: list[LLMMessage], tool_messages: Sequence[Message]
) -> None:
    for message in tool_messages:
        messages.append(
            LLMMessage(
                role='tool',
                content=message.content,
                tool_call_id=message.tool_call_id,
            )
        )


def _assistant_message(message: Message) -> LLMMessage:
    return LLMMessage(
        role='assistant',
        content=message.content,
        tool_calls=tuple(
            LLMToolCall(
                call_id=call.call_id,
                name=call.name,
                arguments=call.arguments,
            )
            for call in message.tool_calls
        ),
    )


def _reference_label(reference: ContextReference) -> str:
    if reference.revision_ver is None:
        return f'{reference.kind}:{reference.target_id}'
    return f'{reference.kind}:{reference.target_id}@v{reference.revision_ver}'


def _json_for_prompt(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
