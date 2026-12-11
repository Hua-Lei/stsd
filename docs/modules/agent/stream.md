# SSE 流式协议契约

> 本文约定 `StartSession`、`Chat` 与 `ResolveOperations` 在 HTTP 层使用 Server-Sent Events（SSE）流式返回时的事件帧形状与顺序。非流式读写接口约定见 [../../api.md](../../api.md)。

## 端点与传输格式

*   `POST /api/projects/{project_id}/agent/sessions`（对应 `StartSession`）
*   `POST /api/agent/sessions/{session_id}/chat`（对应 `Chat`）
*   `POST /api/agent/sessions/{session_id}/decisions`（对应 `ResolveOperations`，请求体为 `{"decisions": [{"operation_id": "op_...", "action": "approve" | "discard"}]}`）

请求头与错误前置校验遵循 [../../api.md](../../api.md)：
*   若请求在进入模型循环前即失败（如缺少 `X-Actor-Id`、项目不存在、会话正处于 `running` 报 `409 SESSION_BUSY`），**直接返回标准 HTTP 错误状态码与 `{"error": {"code": "...", "message": "..."}}` JSON 响应**，不开启 SSE 流。
*   前置校验通过、会话置为 `running` 后，响应头返回 `200 OK` 与 `Content-Type: text/event-stream; charset=utf-8`，随后按序推送 SSE 事件帧。
*   批量决议接口先同步完成整批前置校验与操作决议（写库或拒绝回执）并落库，再开启 SSE 流推送后续模型输出；前置校验或决议阶段的失败（`invalid` 决议、操作不存在/跨会话/非 pending、会话忙）整批拒绝并返回标准 JSON 错误，不开启流。

每个 SSE 事件帧由两行组成，帧与帧之间以空行（`\n\n`）分隔：

```text
event: <event_type>
data: <单行 JSON 字符串>


```

## 事件帧目录

一条流按时间顺序由以下事件帧构成：

批量决议的流有两种形态：若整批处理后仍有未提交的 `pending` 操作，或续跑无法启动，流只包含 `session_started` 和 `done` 两帧，`session_started.status` 为当前会话状态（通常是 `awaiting_op`）；若已无挂起操作，服务端只续跑一次模型循环，其余帧与 `Chat` 相同。所有决议结果与续跑产生的消息在 `done` 推送前已落库，前端收到 `done` 后重新读取 `get_session` 刷新完整状态。

### 1. `session_started`（每条流的第一帧）

通知前端本次流关联的 `session_id` 及当前状态（尤其在 `StartSession` 时，前端在第一帧即可拿到新创建的 `session_id`）：

```json
{"session_id": "ses_...", "project_id": "proj_...", "status": "running"}

```

### 2. `thinking_delta`（可选，深度思考增量）

当底层模型开启思考模式（Reasoning）时，实时推送思考过程的文本片段：

```json
{"delta": "先检查 v0.1 的 OpenAPI 文档中登录接口的参数定义..."}

```

### 3. `tool_call`（只读工具执行通知）

当 Agent 在循环内调用只读工具时推送，供前端展示实时动作状态（如“正在读取目录树…”）：

```json
{"tool_call_id": "call_...", "name": "list_openapi_endpoints", "arguments": {"proj_ver": "v0.1"}}

```

### 4. `message_delta`（回复正文增量）

Agent 输出给用户的自然语言回复文本片段：

```json
{"delta": "根据 v0.1 接口文档，我为您规划了以下测试点："}

```

### 5. `operation_created`（写工具被拦截为待审批卡片）

当模型调用需审批的写工具并被系统拦截落库为 `pending` 状态的 `Operation` 时推送，载荷即 `OperationView` 的完整字段：

```json
{
  "operation_id": "op_...",
  "session_id": "ses_...",
  "kind": "add_testpoint",
  "status": "pending",
  "payload": {
    "section_id": "sec_...",
    "proj_ver": "v0.1",
    "name": "登录成功返回令牌",
    "description": "..."
  },
  "created_at": "2026-12-02T10:00:00Z"
}

```

### 6. `done`（流正常结束的最后一帧）

本轮模型工具循环完毕、所有消息与 `Operation` 已持久化、且会话状态已更新为 `idle` 或 `awaiting_op` 后推送。收到此帧后服务端立即关闭流：

```json
{
  "session_id": "ses_...",
  "status": "awaiting_op",
  "pending_operation_ids": ["op_..."]
}

```

### 7. `error`（流中途异常结束的最后一帧）

若流已经开启后遭遇上游模型超时或中断，服务端在回滚会话状态为 `idle` 后推送一条 `error` 帧并关闭流，结构与全局错误一致：

```json
{
  "error": {
    "code": "LLM_PROVIDER_ERROR",
    "message": "upstream model request timed out"
  }
}

```



