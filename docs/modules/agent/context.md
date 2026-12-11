# 上下文注入与引用契约

## 为什么需要结构化引用

用户在界面中常会有两类带指代的交互：

1.  **界面多选提问**：在用例树或列表中勾选若干个测试点、目录或某次运行结果，输入 `"帮我把这几个测试点升级到 v0.2"`。
2.  **单点快捷动作**：在某条草稿修订页点击 `"生成 pytest 实现"`，或在运行报告页点击 `"分析失败原因"`。

这两类场景统一通过 `StartSession` 与 `Chat` 的 `references: Sequence[ContextReference]` 参数传递实体标识列表，前端只传 ID，不自行拼接业务文本。

## ContextReference 形状

每条 `ContextReference` 由类型 `kind`、目标标识 `target_id` 及可选的 `revision_ver` 构成：

| `kind` 取值 | `target_id` 含义 | `revision_ver` | 适用场景与注入内容 |
| :--- | :--- | :--- | :--- |
| `"project_version"` | 版本号（`proj_ver`，如 `"v0.1"`） | 必须为空 | 用户显式指定参考某版本；注入版本文档目录、说明性文档（总量不超阈值时全文）与各 OpenAPI 文档的紧凑接口目录 |
| `"section"` | 目录节点 ID（`node_id`） | 必须为空 | 用户选中某个目录要求规划用例；注入该目录路径及其直接子节点列表 |
| `"testpoint"` | 测试点 ID（`testpoint_id`） | 必须为空 | 用户在树上多选一个或多个测试点；默认按各测试点的**最新修订**读取详情注入 |
| `"testpoint_revision"` | 测试点 ID（`testpoint_id`） | 必填（正整数） | 单点快捷生成实现或针对特定历史修订提问；注入该指定修订的详情、已绑定的实现声明与代码文件，并附带其所属 `proj_ver` 的 OpenAPI 紧凑接口目录 |
| `"task_run"` | 运行记录 ID（`run_id`） | 必须为空 | 在运行报告页要求分析失败原因；注入该次运行的汇总统计与逐修订的 `status`、`output` |

校验规则：

1.  `kind` 不在上表范围内、或 `target_id` 为空字符串时，报 `INVALID_ARGUMENT`。
2.  `kind == "testpoint_revision"` 时 `revision_ver` 必须为正整数；其余 `kind` 下若传入非空的 `revision_ver` 报 `INVALID_ARGUMENT`。
3.  被引用的实体必须存在且属于当前会话的 `project_id`（`task_run` 关联的任务须属于该项目）；若引用不存在或跨项目，在开启流之前的前置校验阶段直接抛出对应的 `*_NOT_FOUND` 错误。

## 存储态与模型态分离

`references` 在持久化与模型调用两个层面分别处理：

1.  **存储态（`SessionView.messages`）**：
    数据库中的 `user` 消息只保存用户原始输入的 `prompt` 文本与 `references` 标识列表，**不**把展开后的几千字文档或代码写进用户的聊天记录，保证前端渲染对话气泡与引用标签（Chip）时干净紧凑。
2.  **模型态（发给 `LLMClient` 的上下文）**：
    在发起本轮模型推理前，由上下文装配器根据 `references` 通过只读端口实时拉取实体快照，作为临时上下文块附加到发往模型的消息中。

## 三层上下文装配规则

每次调用 `LLMClient` 时，送入模型的上下文按以下三层顺序拼装：

1.  **平台静态规范层（System Prompt）**：
    声明 Agent 的职责边界（读工具自动执行、写工具拦截为 `Operation` 待人工审批）以及 [../../contracts/implementation-spec.md](../../contracts/implementation-spec.md) 的硬性约束（例如 `pytest` 平台代码必须从环境变量 `STSD_BASE_URL` 读取被测地址）。
2.  **项目环境快照层（Ambient Project Context）**：
    每轮推理开始时自动从 `ProjectContextReader` 与 `LibraryReader` 读取当前项目的轻量概览（`project_id`、项目名称、已注册的 `proj_ver` 列表、根目录下一级 Section 的 ID 与名称），使模型无需盲目调工具即可获知项目顶层坐标。
3.  **会话历史与当轮引用展开层（Session History & Hydrated References）**：
    *   按序排列历史 `user`、`assistant`、`tool` 消息（含此前 `Operation` 被 `approved` 或 `discarded` 的闭合回执）；
    *   对本轮用户消息携带的 `references` 进行展开：当选中的测试点数量不超过阈值（默认 5 个）时，直接内联展开其修订详情与代码；当批量选中数量超过阈值时，仅内联展开摘要表（`testpoint_id`、`name`、`latest_revision_ver`、`status`），由模型按需调用 `get_testpoint_detail` 深入读取。

## 版本文档与 OpenAPI 的内联规则

引用 `project_version` 时先输出版本文档目录（`doc_id | name | kind | 字数/接口数`）。说明性文档（`requirements`）总量不超过 `docs_char_limit` 时逐份内联全文并标注 `doc_id`/`name`；超过阈值时不截断，只给目录并提示按 `doc_id` 调用 `get_version_doc`。OpenAPI 文档永不内联原文：按 `summarize_openapi` 渲染带 `doc_id`/`name` 的紧凑接口目录，跨文档合计最多 80 条，超出时提示用 `list_openapi_endpoints` 按 `tag`/`keyword` 检索，并引导用 `get_openapi_endpoint` 读取单接口。引用 `testpoint_revision` 时同样只附带紧凑 OpenAPI 接口目录。
