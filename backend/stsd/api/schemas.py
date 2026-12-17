'''HTTP 请求体。

只描述请求的形状与字段名；业务校验仍由各模块的命令构造与服务层完成，
这里不复制规则。
'''

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from stsd.access import DocumentKind, ScopeItemKind
from stsd.agent.state import ContextKind


class RequestBody(BaseModel):
    '''所有请求体都拒绝未声明的字段，避免拼写错误被静默忽略。'''

    model_config = ConfigDict(extra='forbid')


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------
class CreateUserRequest(RequestBody):
    '''创建用户；密码只用于服务端计算哈希。'''

    name: str
    password: str
    email: str | None = None


class LoginRequest(RequestBody):
    '''用邮箱和密码校验用户身份。'''

    email: str
    password: str


class CreateProjectRequest(RequestBody):
    '''创建项目。``web_config`` 是执行时取绑定值的配置。'''

    name: str
    web_config: dict[str, Any] = Field(default_factory=dict)


class UpdateProjectRequest(RequestBody):
    '''修改项目名称和/或 Web 配置；至少提供一个字段。'''

    name: str | None = None
    web_config: dict[str, Any] | None = None


class EnvironmentRequest(RequestBody):
    '''新增或修改一条环境配置。

    ``variables`` / ``hooks.*.headers`` 里敏感字段的值为 ``null`` 或脱敏
    占位符时表示保留旧值；键被省略表示删除该变量/请求头。
    '''

    id: str | None = None
    name: str = ''
    target_version: str = ''
    base_url: str = ''
    variables: dict[str, Any] = Field(default_factory=dict)
    hooks: dict[str, Any] = Field(default_factory=dict)
    auth_profiles: dict[str, Any] = Field(default_factory=dict)
    allow_trial: bool = True
    is_default: bool | None = None


class TrialRequest(RequestBody):
    '''单条修订试跑的可选参数；省略环境时回落到项目默认环境。'''

    env_id: str | None = None


class DocumentRequest(RequestBody):
    '''项目版本附带的一份文档；``doc_id`` 只在整批替换时用于保留原标识。'''

    kind: DocumentKind
    text: str
    doc_id: str | None = None
    name: str = ''


class ScopeItemRequest(RequestBody):
    '''纳入本轮测试范围的一条条目。'''

    kind: ScopeItemKind = 'requirement'
    ref: str
    title: str = ''
    note: str = ''


class ExclusionItemRequest(RequestBody):
    '''本轮测试的排除项及原因。'''

    target: str
    reason: str = ''


class VersionScopeRequest(RequestBody):
    '''项目版本的本轮测试范围与排除项。'''

    summary: str = ''
    in_scope: list[ScopeItemRequest] = Field(default_factory=list)
    exclusions: list[ExclusionItemRequest] = Field(default_factory=list)


class UpdateProjectVersionScopeRequest(VersionScopeRequest):
    '''更新项目版本的本轮测试范围与排除项。'''


class AddProjectVersionRequest(RequestBody):
    '''添加项目版本及其文档。'''

    proj_ver: str
    docs: list[DocumentRequest] = Field(default_factory=list)
    scope: VersionScopeRequest | None = None


class ReplaceProjectVersionDocsRequest(RequestBody):
    '''整体替换项目版本下的文档列表。'''

    docs: list[DocumentRequest] = Field(default_factory=list)


class AddProjectVersionDocumentRequest(RequestBody):
    '''向版本追加一份文档。'''

    kind: DocumentKind
    text: str
    name: str = ''


class UpdateProjectVersionDocumentRequest(RequestBody):
    '''按 doc_id 更新一份文档；``name`` 省略时保留原名称。'''

    text: str
    name: str | None = None


class AddProjectMemberRequest(RequestBody):
    '''把已有用户加入项目。'''

    user_id: str


# ---------------------------------------------------------------------------
# 用例库
# ---------------------------------------------------------------------------
class CreateSectionRequest(RequestBody):
    '''创建目录节点；``parent_id`` 为空表示根下。'''

    name: str
    parent_id: str | None = None


class RequirementRefRequest(RequestBody):
    '''一条需求关联；doc_id、title 与 excerpt 均可选。'''

    req_id: str
    doc_id: str | None = None
    title: str = ''
    excerpt: str = ''


class TestCaseSpecRequest(RequestBody):
    '''结构化测试用例要素。'''

    category: Literal[
        'normal', 'boundary', 'permission', 'exception', 'other'
    ] | None = None
    priority: Literal['P0', 'P1', 'P2', 'P3'] | None = None
    endpoint: str = ''
    preconditions: str = ''
    request_params: str = ''
    expected: str = ''
    cleanup: str = ''


class AddTestPointRequest(RequestBody):
    '''新建测试点，同时产生第一条修订。'''

    section_id: str
    name: str
    proj_ver: str
    description: str = ''
    requirements: list[RequirementRefRequest] = Field(default_factory=list)
    spec: TestCaseSpecRequest | None = None


class ReviseTestPointRequest(RequestBody):
    '''为测试点产生一条新修订；实现随后单独设置。'''

    proj_ver: str
    name: str
    description: str = ''
    requirements: list[RequirementRefRequest] = Field(default_factory=list)
    spec: TestCaseSpecRequest | None = None


class UpdateDraftRevisionRequest(RequestBody):
    '''原地更新草稿修订的名称、描述、需求关联与结构化规格；冻结修订不可改。'''

    name: str
    description: str = ''
    proj_ver: str | None = None
    requirements: list[RequirementRefRequest] = Field(default_factory=list)
    spec: TestCaseSpecRequest | None = None


class SetImplementationRequest(RequestBody):
    '''整包设置草稿修订的实现。

    ``implementation`` 的形状见 ``docs/contracts/implementation-spec.md``；
    ``files`` 是包内路径到文件内容的映射。
    '''

    implementation: dict[str, Any]
    files: dict[str, str]


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------
class CreateTaskRequest(RequestBody):
    '''创建草稿任务；``env_id`` 选择执行时要使用的环境配置。'''

    project_version: str | int
    title: str | None = None
    env_id: str | None = None
    source_task_id: str | None = None
    source_run_id: str | None = None


class RenameTaskRequest(RequestBody):
    '''修改任务标题；锁定后仍可改。'''

    title: str | None = None


class SetTaskEnvironmentRequest(RequestBody):
    '''修改草稿任务选择的环境配置。'''

    env_id: str | None = None


class TaskItemsRequest(RequestBody):
    '''批量加入或移除任务条目。'''

    testpoint_ids: list[str]


class AddTaskItemsRequest(TaskItemsRequest):
    '''批量加入任务条目；可按测试点指定要加入的修订号。'''

    pin_versions: dict[str, int] | None = None


# ---------------------------------------------------------------------------
# 失败研判
# ---------------------------------------------------------------------------
AnalysisCategoryValue = Literal[
    'product_defect', 'case_error', 'environment_issue'
]


class EvidenceRefRequest(RequestBody):
    '''一条判据引用；HTTP 现场只记下标，正文仍由结果接口按需读取。'''

    kind: Literal['check', 'http_trace', 'output', 'manual']
    label: str = ''
    check_name: str = ''
    trace_index: int | None = None
    excerpt: str = ''
    note: str = ''


class CreateAnalysisRequest(RequestBody):
    '''为一条未通过的执行结果创建研判记录。'''

    run_id: str
    testpoint_id: str
    revision_ver: int
    category: AnalysisCategoryValue | None = None
    basis: str = ''
    suggested_category: AnalysisCategoryValue | None = None
    model_analysis: str = ''
    evidence: list[EvidenceRefRequest] = Field(default_factory=list)
    expected: str = ''
    actual: str = ''
    repro_steps: str = ''
    environment: str = ''


class UpdateAnalysisRequest(RequestBody):
    '''整包替换草稿研判的内容；身份字段不可改。'''

    category: AnalysisCategoryValue | None = None
    basis: str = ''
    suggested_category: AnalysisCategoryValue | None = None
    model_analysis: str = ''
    evidence: list[EvidenceRefRequest] = Field(default_factory=list)
    expected: str = ''
    actual: str = ''
    repro_steps: str = ''
    environment: str = ''


class AddVerificationRequest(RequestBody):
    '''把一次回归 Run 登记为已确认产品缺陷的回归验证。'''

    run_id: str
    note: str = ''


class AssistAnalysisRequest(RequestBody):
    '''对一条未通过结果发起一次模型辅助研判。'''

    run_id: str
    testpoint_id: str
    revision_ver: int


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------
class ContextReferenceRequest(RequestBody):
    '''用户带指代的一条结构化引用；只传标识，不传展开后的文本。'''

    kind: ContextKind
    target_id: str
    revision_ver: int | None = None


class StartSessionRequest(RequestBody):
    '''创建会话并立即执行首轮模型循环。'''

    prompt: str
    references: list[ContextReferenceRequest] = Field(default_factory=list)


class ChatRequest(RequestBody):
    '''在已有会话中追加用户指令并执行新一轮模型循环。'''

    prompt: str
    references: list[ContextReferenceRequest] = Field(default_factory=list)


class OperationDecisionRequest(RequestBody):
    '''对一条 pending 操作的决议。'''

    operation_id: str
    action: Literal['approve', 'discard']


class ResolveOperationsRequest(RequestBody):
    '''会话级批量审批决议。'''

    decisions: list[OperationDecisionRequest] = Field(min_length=1)


class UpdateLLMConfigRequest(RequestBody):
    '''更新模型服务连接配置。

    ``api_key`` 省略或为 null 时保留服务端已保存的密钥，传空字符串清除；
    ``max_tokens`` / ``timeout`` 省略时保留当前值。
    '''

    protocol: Literal['openai', 'anthropic'] = 'openai'
    model: str = ''
    base_url: str | None = None
    api_key: str | None = None
    max_tokens: int | None = Field(default=None, ge=1)
    timeout: float | None = Field(default=None, gt=0)


# ---------------------------------------------------------------------------
# 错误响应
# ---------------------------------------------------------------------------
class ErrorDetail(BaseModel):
    '''一个稳定的错误码和面向开发者的说明。'''

    code: str
    message: str


class ErrorResponse(BaseModel):
    '''所有失败响应的形状。'''

    error: ErrorDetail


ERROR_RESPONSES: dict[int, dict[str, Any]] = {
    422: {
        'model': ErrorResponse,
        'description': '请求参数或实现声明不合法',
    },
}
