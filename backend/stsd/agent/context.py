'''上下文装配与三层模型上下文。

``ContextAssembler`` 在调用模型前拼装三层上下文：

1. 平台静态规范（``SYSTEM_PROMPT``，含实现声明契约的硬性约束）；
2. 项目顶层环境快照（项目、版本列表、根目录一级节点）；
3. 会话历史与当轮 ``references`` 的按需展开——存储态只保留引用 ID，模型态
   才通过只读端口拉取实体快照。引用不存在或跨项目在开启流之前抛错。

渲染与批量阈值判断是纯函数；``ContextAssembler`` 只负责去端口取数据。
'''

from __future__ import annotations

import hashlib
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
    VersionScopeRecord,
)
from stsd.agent.state import ContextKind, ContextReference, Message, SessionState
from stsd.shared.openapi import (
    InvalidOpenAPISpec,
    OpenAPIEndpointSummary,
    OpenAPIOverview,
    summarize_openapi,
)

SYSTEM_PROMPT = '''\
你是 STSD 平台的测试用例 Agent，在一个项目内协助用户规划、修订测试点并编写实现。

职责边界：
- 只读工具（项目版本、项目环境、文档目录与单文档、OpenAPI 接口目录与单接口定义、用例树、测试点与实现、运行记录，以及可用时的 run_trial）直接执行，结果会作为工具消息返回给你。
- 看版本文档先调用 list_version_docs 拿目录；说明性文档用 get_version_doc(proj_ver, doc_id) 读取全文；接口文档用 list_openapi_endpoints 浏览/过滤，再用 get_openapi_endpoint 获取完整参数、请求/响应体与鉴权定义，不要凭空猜测路径或字段名。
- 规划测试点前先调用 get_version_scope(proj_ver) 确认本轮测试范围与排除项；优先覆盖 in_scope 中的需求与接口，严禁为 exclusions 中明确排除的对象生成测试点。
- 需要分析需求覆盖率时调用 get_version_coverage(proj_ver)，检查未覆盖需求、仅草稿覆盖需求与未映射测试点；可根据文档辅助调用 update_version_scope（需人工审批）维护本轮范围与排除项。
- 涉及版本升级或跨版本用例库维护时，先调用 diff_project_versions(base_ver, target_ver) 对比 OpenAPI 接口、需求文档与范围差异，优先围绕 to_revise（需修订）、to_deprecate_or_review（需评审/废弃）和 uncovered_new_items（新增未覆盖项）提出精准变更。
- 编写或修订 API 测试用例前先调用 list_project_environments 查看项目环境配置，优先复用其中的环境绑定与角色鉴权配置。
- 当用户要求根据接口文档配置测试环境或鉴权时，先调用 list_project_environments 与 OpenAPI 工具读取现有环境与接口定义，再调用 upsert_project_environment 提交审批；env_id 已存在时更新该环境，省略或传新 id 时新建环境。
- 严禁向用户索要或在 upsert_project_environment 参数中填写明文密码、Token、API Key 等真实凭据；相关字段留空或省略即可。平台会自动剥离敏感值：更新已有环境时保留旧密文，新建时置空待补填；审批通过后，根据返回的 unconfigured_secrets 提醒用户前往环境配置界面补填凭据。
- 若目标环境配置了 auth_profiles，实现中优先直接用 json.loads(os.environ['STSD_AUTH_<ROLE>_HEADERS']) 作为请求头（<ROLE> 为角色名大写），或读取 STSD_AUTH_<ROLE>_TOKEN；不要在每个测试用例里重复手写登录逻辑或硬编码账号密码。
- 仅当测试用例本身就在验证登录、鉴权失败、越权或无效 Token 场景时，才主动构造登录请求或覆盖/省略平台注入的鉴权头。
- 规划或修订测试点（add_testpoint、revise_testpoint）时，应同步填写 requirements 需求关联（含需求编号 req_id、文档 doc_id、标题 title 与关键原文摘录 excerpt）和 spec 结构化要素（场景分类 category：normal/boundary/permission/exception/other、优先级 priority、目标接口 endpoint、前置条件 preconditions、请求参数 request_params、期望与判据 expected、清理策略 cleanup），覆盖正常、边界与权限场景。
- 写工具（create_section、add_testpoint、revise_testpoint、set_implementation、create_task、add_task_items、upsert_project_environment、update_version_scope）不会立即执行：系统把它们拦截成待审批操作，用户同意后才写入用例库或项目配置。不要声称已经写入，要告诉用户等待审批。
- create_task 在指定项目版本下创建草稿任务，回执里给出 task_id；add_task_items 把测试点加入这个草稿任务，items 的每一项都必须给出已冻结修订的 revision_ver（修订钉选），不能引用草稿修订。
- project_id 由系统绑定在当前会话上，不要猜测、也不要引用其他项目的标识；引用实体时使用工具返回的真实 ID，不确定就先读。
- create_section 的 parent_id 是父目录 ID；创建根目录时省略该字段或传 JSON null，不要传字符串 "null"。
- 用户消息里可能附带结构化引用，其展开内容会在当轮上下文块中给出。

实现声明契约（docs/contracts/implementation-spec.md）：
- 平台支持两种实现引擎：pytest（功能/接口测试，默认）与 k6（性能/压力测试），通过 implementation.kind 指定（"pytest" 或 "k6"）。
- set_implementation 只需给出 kind（缺省 pytest）、requirements 与 runtime_spec；source 由系统按 files 自动生成内容哈希，inputs 缺省为 ["base_url"]，不需要自己计算。
- pytest 实现：runtime_spec.main_file 必须在 files 里；requirements 给出 python_version 与 pip 依赖行；从 os.environ["STSD_BASE_URL"] 读取被测地址，HTTP 请求优先使用 httpx 或 requests 并显式设置超时（如 timeout=5.0）。
- k6 性能测试实现：runtime_spec.main_file 为 JS 入口脚本（如 load_test.js），可在 runtime_spec 声明可选的 vus、duration（如 "10s"）或 iterations，requirements.k6_version 缺省为 "0.54"；脚本从 __ENV.STSD_BASE_URL 读取被测地址，从 __ENV.STSD_AUTH_<ROLE>_HEADERS（JSON.parse）或 __ENV.STSD_AUTH_<ROLE>_TOKEN 读取鉴权；必须通过 k6 的 check() 与 export const options = { thresholds: { ... } } 表达确定性性能判定标准（例如 http_req_failed: ['rate<0.01']、http_req_duration: ['p(95)<500']）。
- 实现挂在草稿修订上，用 set_implementation 整包替换；形状由系统在审批时校验。

被测系统状态与用例隔离规范：
- 平台每次执行都会注入 STSD_RUN_ID 与 STSD_TEST_PREFIX（形如 stsd_8f3a1c2d），这是本次执行的唯一命名空间。
- 创建用户、订单、商品等带唯一约束的资源时，不要写死名称、邮箱或单号；用 os.environ.get('STSD_TEST_PREFIX', 'stsd') 拼接前缀与随机后缀。
- 需要前置数据时优先在 pytest fixture 里通过被测 API 现场创建；接口支持删除或取消时，在 yield 后用 try/except 清理，清理失败不得掩盖主断言；同时让测试函数体聚焦核心被测接口调用，便于平台准确区分业务成功与业务拒绝。
- 多账号测试中严禁删除或修改 auth_profiles 预置账号本身；清理时仅清理带 STSD_TEST_PREFIX 前缀的测试数据并使用对应角色的 STSD_AUTH_<ROLE>_HEADERS，或在环境的 after_run 钩子上配置 auth_role（指定角色名或 "*" 逐角色清理）。
- 测试之间不要有顺序依赖；查询列表时验证本次创建的目标记录存在且字段正确，不要写 assert len(items) == 1 这类对历史数据敏感的断言。

回答用中文，给出可执行的下一步；涉及写操作时说明将要创建或修改什么。'''

SYSTEM_PROMPT_SEMVER = 'v1.2'
SYSTEM_PROMPT_VERSION = (
    f'{SYSTEM_PROMPT_SEMVER}-'
    f'{hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:8]}'
)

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

OPENAPI_CATALOG_LIMIT = 80
'''单次上下文内联的 OpenAPI 接口目录条数上限（跨文档合计）。'''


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
            scope_getter = getattr(deps.projects, 'get_version_scope', None)
            scope = (
                scope_getter(project_id, target_id)
                if scope_getter is not None
                else None
            )
            return ReferenceData(
                reference=reference,
                body=render_version_documents(
                    documents,
                    proj_ver=target_id,
                    char_limit=deps.settings.docs_char_limit,
                    scope=scope,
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
                render_openapi_catalog(
                    openapi, proj_ver=detail.proj_ver
                )
                if openapi
                else f'接口文档:（项目版本 {detail.proj_ver} 没有接口文档）'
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


def render_version_documents(
    documents: Sequence[ProjectDocument],
    *,
    proj_ver: str,
    char_limit: int,
    scope: VersionScopeRecord | None = None,
) -> str:
    '''渲染版本引用：范围与排除项 + 文档目录 + 说明性文档全文或读取提示 + OpenAPI 目录。'''

    parts: list[str] = []
    if scope is not None and (
        scope.summary or scope.in_scope or scope.exclusions
    ):
        parts.append(render_version_scope(scope))
    if not documents:
        parts.append('（该版本没有文档）')
        return '\n\n'.join(parts)
    parts.append(render_document_inventory(documents))
    explanatory = [
        document for document in documents if document.kind != 'openapi'
    ]
    if explanatory:
        total_chars = sum(len(document.text) for document in explanatory)
        if total_chars <= char_limit:
            parts.extend(
                f'### 文档 {document.doc_id}（{document.name} / '
                f'{document.kind}）\n{document.text}'
                for document in explanatory
            )
        else:
            parts.append(
                f'说明性文档共 {len(explanatory)} 份、{total_chars} 字符，'
                f'超过内联阈值 {char_limit}；这里不截断，请按 doc_id 调用 '
                'get_version_doc(proj_ver, doc_id) 按需读取。'
            )
    openapi = [
        document for document in documents if document.kind == 'openapi'
    ]
    if openapi:
        parts.append(render_openapi_catalog(openapi, proj_ver=proj_ver))
    else:
        parts.append('接口文档:（该版本没有接口文档）')
    return '\n\n'.join(parts)


def render_version_scope(scope: VersionScopeRecord) -> str:
    lines = ['### 本轮测试范围与排除项']
    if scope.summary:
        lines.append(f'- 范围概述: {scope.summary}')
    if scope.in_scope:
        lines.append('- 纳入范围:')
        for item in scope.in_scope:
            title = f'（{item.title}）' if item.title else ''
            note = f' — {item.note}' if item.note else ''
            lines.append(f'  - [{item.kind}] {item.ref}{title}{note}')
    if scope.exclusions:
        lines.append('- 明确排除（勿生成用例）:')
        for excl in scope.exclusions:
            reason = f'：{excl.reason}' if excl.reason else ''
            lines.append(f'  - {excl.target}{reason}')
    return '\n'.join(lines)


def render_document_inventory(
    documents: Sequence[ProjectDocument],
) -> str:
    lines = [
        '## 版本文档目录',
        '| doc_id | name | kind | 字数/接口数 |',
        '| --- | --- | --- | --- |',
    ]
    for document in documents:
        if document.kind == 'requirements':
            count = len(document.text)
        else:
            count = _openapi_endpoint_count_label(document)
        lines.append(
            f'| {document.doc_id} | {document.name} | '
            f'{document.kind} | {count} |'
        )
    return '\n'.join(lines)


def _openapi_endpoint_count_label(document: ProjectDocument) -> str:
    try:
        return str(len(summarize_openapi(document.text).endpoints))
    except InvalidOpenAPISpec:
        return '解析失败'


def render_openapi_catalog(
    documents: Sequence[ProjectDocument],
    *,
    proj_ver: str,
) -> str:
    '''把多份 OpenAPI 文档渲染成带 doc_id 的紧凑接口目录。'''

    parts: list[str] = []
    budget = OPENAPI_CATALOG_LIMIT
    truncated = False
    for document in documents:
        try:
            overview = summarize_openapi(document.text)
        except InvalidOpenAPISpec as exc:
            parts.append(
                f'### 接口文档 {document.doc_id}（{document.name}）\n'
                f'OpenAPI 解析失败：{exc}'
            )
            continue
        if budget <= 0:
            truncated = True
            break
        shown = overview.endpoints[:budget]
        if len(shown) < len(overview.endpoints):
            truncated = True
        parts.append(
            _render_openapi_document_catalog(
                document, overview, shown=shown
            )
        )
        budget -= len(shown)
    hints: list[str] = []
    if truncated:
        hints.append(
            f'接口目录合计只内联前 {OPENAPI_CATALOG_LIMIT} 条；可用 '
            'list_openapi_endpoints(proj_ver, tag=..., keyword=...) '
            '按标签或关键词检索。'
        )
    hints.append(
        '需要某接口的完整参数、请求/响应体与鉴权定义时，调用 '
        f'get_openapi_endpoint(proj_ver="{proj_ver}", method=..., path=..., '
        'doc_id=...)。'
    )
    parts.append('\n'.join(hints))
    return '\n\n'.join(parts)


def _render_openapi_document_catalog(
    document: ProjectDocument,
    overview: OpenAPIOverview,
    *,
    shown: Sequence[OpenAPIEndpointSummary],
) -> str:
    lines = [
        (
            f'### 接口文档 {document.doc_id}（{document.name} / '
            f'OpenAPI {overview.spec_version}）'
        )
    ]
    if overview.servers:
        lines.append('- servers: ' + ', '.join(overview.servers))
    if overview.security_schemes:
        lines.append(
            '- security schemes: '
            + ', '.join(overview.security_schemes)
        )
    lines.append(
        f'- 接口目录（共 {len(overview.endpoints)} 条，'
        f'展示 {len(shown)} 条）:'
    )
    lines.extend(_endpoint_catalog_line(endpoint) for endpoint in shown)
    return '\n'.join(lines)


def _endpoint_catalog_line(endpoint: OpenAPIEndpointSummary) -> str:
    summary = f' — {endpoint.summary}' if endpoint.summary else ''
    tags = f' [{", ".join(endpoint.tags)}]' if endpoint.tags else ''
    deprecated = '（已废弃）' if endpoint.deprecated else ''
    return (
        f'  - {endpoint.method} {endpoint.path}'
        f'{summary}{tags}{deprecated}'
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
    lines = [
        f'- testpoint_id: {detail.testpoint_id}',
        f'- 修订: v{detail.revision_ver}',
        f'- 名称: {detail.name}',
        f'- 描述: {detail.description}',
        f'- 项目版本: {detail.proj_ver}',
        f'- 状态: {detail.status}',
    ]
    if detail.requirements:
        lines.append(
            f'- 需求关联: {_json_for_prompt([dict(item) for item in detail.requirements])}'
        )
    if detail.spec:
        lines.append(f'- 结构化规格: {_json_for_prompt(dict(detail.spec))}')
    lines.append(f'- 实现声明: {implementation}')
    return '\n'.join(lines)


def render_implementation_files(
    files: Mapping[str, str], *, limit: int
) -> str:
    if not files:
        return '实现文件:（该修订尚无实现）'
    parts = ['实现文件:']
    for path, content in files.items():
        parts.append(f'```{path}\n{truncate_text(content, limit)}\n```')
    return '\n'.join(parts)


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
INTERRUPTED_TOOL_MESSAGE = (
    '{"error": {"code": "TURN_ABORTED", '
    '"message": "tool execution was interrupted"}}'
)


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
    answered = {
        message.tool_call_id
        for message in state.messages
        if message.role == 'tool' and message.tool_call_id is not None
    }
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
            for call in message.tool_calls:
                if call.call_id not in answered:
                    messages.append(
                        LLMMessage(
                            role='tool',
                            content=INTERRUPTED_TOOL_MESSAGE,
                            tool_call_id=call.call_id,
                        )
                    )
                    answered.add(call.call_id)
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
