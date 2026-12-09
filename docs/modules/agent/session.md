# 会话与操作拦截状态机

> 本文约定 Agent 模块的会话状态迁移、写工具拦截生命周期与并发事务边界。对外读写接口与外部依赖见 [agent.md](agent.md)。

## Session 状态机

`Session.status` 只有三种取值：

*   `running`：正在执行模型推理或只读工具调用。
*   `awaiting_op`：本轮推理因触发了需审批的写工具而挂起，存在至少一条 `pending` 状态的 `Operation` 等待用户决定。
*   `idle`：本轮推理已得出最终回复，且当前没有挂起的 `pending` 操作。

状态迁移规则：

1.  **创建会话（`StartSession`）**：会话以 `running` 状态落库 → 执行模型工具循环 → 若本轮拦截到了写工具则迁入 `awaiting_op`，否则迁入 `idle`。
2.  **继续对话（`Chat`）**：
    *   前置条件：`status` 为 `idle` 或 `awaiting_op`；若为 `running` 直接拒绝（`SESSION_BUSY`）。
    *   若当前为 `awaiting_op`，在同一事务内先把该会话下所有 `pending` 的 `Operation` 批量置为 `discarded`，并补齐对应的工具取消回执消息，随后将 `status` 置为 `running`。
    *   模型循环结束后的去向与 `StartSession` 相同（`awaiting_op` 或 `idle`）。
3.  **审批或丢弃操作（`ApproveOperation` / `DiscardOperation`）**：
    *   前置条件：目标 `Operation` 必须为 `pending`，且所属会话不在 `running` 状态。
    *   处理该条 `Operation` 并写入对应的工具结果消息后，若当前会话下已无其余 `pending` 操作，会话状态从 `awaiting_op` 回到 `idle`，并立即以更新后的历史自动继续本轮模型循环（置为 `running`，不追加用户消息）；若同一轮拦截了多条写工具且仍有未处理的 `pending` 操作，会话保持 `awaiting_op`，等最后一条决议后再续跑。

## 工具循环与拦截规则

一轮 `running` 循环内部最多执行 `max_steps`（默认 10 步）模型请求，防止读工具死循环：

1.  **纯文本回复**：模型未发起任何工具调用时，保存 assistant 消息，本轮结束，状态置为 `idle`。
2.  **只读工具调用**：模型仅调用只读工具时，立即通过只读端口执行工具，将结果作为 `tool` 消息追加到会话上下文，继续下一轮模型请求。
3.  **写工具拦截（含读写混合）**：
    *   若模型在同一轮 `tool_calls` 中同时发起了只读工具和写工具，先执行只读工具并记录结果；
    *   对每一条写工具调用，不执行真实写入，而是在会话下创建一条 `status='pending'` 的 `Operation`（保存 `tool_call_id`、`kind` 与 `payload`）；
    *   一旦本轮产生了至少一条 `Operation`，**立即停止向模型发起下一步请求**，会话状态置为 `awaiting_op`，将决定权交还用户。

## Approve / Discard 后的上下文闭合

大模型 API（OpenAI Chat Completions / Responses 格式）要求每一条带 `tool_calls` 的 assistant 消息之后，每个 `tool_call_id` 都必须有对应的 `tool` 角色消息闭合，否则后续 `Chat` 会报协议格式错误。

因此，每条被拦截的 `Operation` 必须在决议时刻向会话追加一条对应的 `tool` 消息（绑定其 `tool_call_id`）：

*   **`ApproveOperation` 执行成功**：调用 `LibraryWriter` 成功后，`Operation` 状态置为 `approved`，记录产出的实体标识（如 `testpoint_id`、`revision_ver`），并追加 `tool` 消息说明已执行成功及产出的 ID。
*   **`ApproveOperation` 遇到业务冲突**：若 `LibraryWriter` 抛出 `LibraryError`（如目标目录在等待审批期间已被删除 `NODE_DELETED`、或修订已冻结 `REVISION_FROZEN`），`Operation` 状态置为 `discarded`（或记录 `error_code`），追加 `tool` 消息说明因业务冲突执行失败，并在返回的视图中携带该错误信息，不中断会话。
*   **`DiscardOperation` 或因新 `Chat` 自动作废**：`Operation` 状态置为 `discarded`，追加 `tool` 消息 `"rejected by user"`，保证下一轮 `Chat` 发送给模型的消息历史永远合法闭合。

## 事务边界约定

模型推理与外部工具调用耗时长达数秒至数十秒，**严禁在持有数据库写事务（`with uow`）期间调用 `LLMClient`**，以防锁死 SQLite 或耗尽连接池。

每轮 `StartSession` / `Chat` 必须拆分为短事务：

1.  **前置短事务**：校验会话非 `running` → 作废遗留 `pending` 操作 → 追加用户消息并将会话置为 `running` → 提交事务释放连接。
2.  **无事务执行期**：在事务外调用 `LLMClient` 与只读端口（只读端口各自使用独立的短只读事务）。
3.  **收尾短事务**：开启新事务 → 写入本轮新增的 assistant/tool 消息与拦截生成的 `Operation` → 将会话状态更新为 `idle` 或 `awaiting_op` → 提交事务；若模型调用异常，在 `finally` 短事务中将会话退回 `idle` 并释放锁。