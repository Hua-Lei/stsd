# Agent 模块规格

管理项目内的 AI 会话与变更审批
围绕项目文档、用例树与执行结果进行多轮工具调用，将对用例库的写意图拦截为待审批操作（`Operation`），经人工同意后才写入用例库。

会话状态机见 [session.md](session.md)，上下文引用与装配见 [context.md](context.md)，挂载工具与快捷模板见 [tools.md](tools.md)，SSE 流式协议见 [stream.md](stream.md)。

## 概念

会话（`Session`）归属于单个项目与创建者，承载一段连续的上下文消息流。每次用户输入或审批动作推进会话走完一轮模型推理与工具循环。

操作（`Operation`）是模型发起、被系统拦截挂起的写工具调用。一条操作对应一次对用例库的原子写意图，状态只能从 `pending` 单向变为 `approved` 或 `discarded`。

固定模板场景（例如为单条测试点修订生成实现）不另立通道，统一通过 `StartSession`/`Chat` 传入结构化上下文引用列表（`references`）。

## 对外部模块的依赖

Agent 自己定义只读端口与用例库写端口，具体适配在 `stsd.integration` 中实现：

*   `ProjectContextReader`：向 Access 读取项目信息、版本列表、版本文档目录与单份文档（按 `doc_id`），供文档目录与 OpenAPI 工具使用。
*   `LibraryReader`：向用例库读取目录树（`get_section_tree`）、修订详情（`get_testpoint_detail`）与实现文件（`get_implementation_files`）。
*   `RunReader`：向结果系统读取任务执行记录（`list_runs`、`get_run`）。
*   `LibraryWriter`：仅在 `ApproveOperation` 时调用，向用例库执行创建目录、新增测试点、修订测试点或设置草稿实现。
*   `TrialRunner`（可选）：在会话内支持调用执行器的 `exec_testcase_for_test` 同步试跑单条修订。
*   `LLMClient`：模型推理与工具调用的外部基础设施端口，定义在 `stsd/agent/ports.py`。

## 写操作

生成类与审批类写操作（`StartSession`、`Chat`、`ApproveOperation`、`DiscardOperation`）在应用门面上都同时支持同步返回完整 `SessionView` 与事件流两种形态；HTTP 层对四者统一使用 SSE 返回（见 [stream.md](stream.md)），审批后续跑的事件帧与 `Chat` 相同。

*   `StartSession(actor_id, project_id, prompt, references=())` 创建新会话并立即执行首轮模型循环。`project_id` 经 `ProjectContextReader` 确认存在；`references` 可选，按 [context.md](context.md) 展开为首轮引用的实体上下文。
*   `Chat(actor_id, session_id, prompt, references=())` 在已有会话中追加用户指令并执行新一轮模型循环。`references` 可选，为本轮补充实体上下文；若该会话下存在尚未处理的 `pending` 操作，先自动将其全部置为 `discarded` 再进入本轮推理。
*   `ApproveOperation(actor_id, operation_id)` 审批同意一条 `pending` 操作。立即通过工具注册表执行对应的用例库写操作，并将执行结果（成功产出的标识或业务错误）作为工具返回写回会话历史；若处理完已无其他 `pending` 操作，自动用更新后的历史继续本轮模型循环（不追加用户消息），返回的 `SessionView` 已包含续跑产生的消息与新的待审批操作。
*   `DiscardOperation(actor_id, operation_id)` 放弃一条 `pending` 操作，不触碰用例库，向会话历史写回 `rejected by user` 的拒绝回执；若已无其他 `pending` 操作，同样自动继续本轮模型循环。

## 读接口

读接口返回不可变的读模型：

*   `get_session(actor_id, session_id)` 返回 `SessionView`，包含 `session_id`、`project_id`、`actor_id`、`title`、`status`（`idle`、`running`、`awaiting_op`）、完整消息列表 `messages`、以及该会话关联的 `operations` 列表。
*   `list_sessions(actor_id, project_id)` 按更新时间倒序返回当前用户在该项目下的 `SessionSummary` 列表。

## 事件

暂无发出，也暂无订阅。与用例库的写入交互在 `ApproveOperation` 中通过 `LibraryWriter` 同步完成。

## 错误

所有错误继承 `AgentError` 并带稳定 `code`：

*   `InvalidArgument`（`INVALID_ARGUMENT`）入参为空、上下文引用格式不合法
*   `ProjectNotFound`（`PROJECT_NOT_FOUND`）所属项目不存在
*   `SessionNotFound`（`SESSION_NOT_FOUND`）会话不存在，或不属于当前操作者
*   `SessionBusy`（`SESSION_BUSY`）会话正处于 `running` 状态，拒绝并发请求
*   `OperationNotFound`（`OPERATION_NOT_FOUND`）操作不存在
*   `OperationNotPending`（`OPERATION_NOT_PENDING`）对已处理（`approved` 或 `discarded`）的操作再次审批或丢弃
*   `LLMProviderError`（`LLM_PROVIDER_ERROR`）上游模型调用超时或不可用
*   `*_NOT_FOUND`（`PROJECT_VERSION_NOT_FOUND`、`SECTION_NOT_FOUND`、`TESTPOINT_NOT_FOUND`、`REVISION_NOT_FOUND`、`RUN_NOT_FOUND`）上下文引用指向的实体不存在或跨项目

## 规则

1.  会话按 `(project_id, actor_id)` 归属并持久化，仅创建者可读写自己的会话；刷新页面通过 `get_session` 恢复完整上下文与待审批卡片。
2.  同一会话在同一时刻只能运行一轮推理。进入 `StartSession` 或 `Chat` 时状态置为 `running`，期间对该会话的任何写操作均报 `SESSION_BUSY`。
3.  Agent 在模型循环中只能自由执行只读工具；一旦模型发起写工具调用，循环必须拦截该调用并持久化为 `pending` 状态的 `Operation`，绝不绕过人工审批直接改写用例库。
4.  未处理的 `pending` 操作只在当前回合有效：用户一旦在该会话发起新的 `Chat`，此前所有 `pending` 操作自动失效为 `discarded`，不可再被 `ApproveOperation`。
5.  过期与冲突校验交给工具实施方。发生错误时错误作为工具调用的结果返回，并带 Agent 相关上下文。