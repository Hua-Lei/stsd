# 工具目录与快捷入口契约

> 本文约定 Agent 挂载的只读工具、被拦截写工具（`Operation` 载荷）以及固定模板快捷入口的形状。会话状态机见 [session.md](session.md)。

## 只读工具（自动执行）

只读工具作用域限定在当前会话所属的 `project_id` 内，`project_id` 由执行环境绑定，不让模型自行猜测：

| 工具名 | 参数 | 返回内容摘要 | 对应端口 |
| :--- | :--- | :--- | :--- |
| `list_project_versions` | 无 | 当前项目的版本号列表（如 `["v0.1", "v0.2"]`） | `ProjectContextReader` |
| `list_version_docs` | `proj_ver: str` | 版本文档目录：`doc_id`、`name`、`kind`、`char_count` | `ProjectContextReader.list_version_docs` |
| `get_version_doc` | `proj_ver: str`, `doc_id: str` | 说明性文档返回完整原文；`openapi` 文档返回接口引导（doc_id/name/endpoint_count）而不返回原文 | `ProjectContextReader.get_version_doc` |
| `list_openapi_endpoints` | `proj_ver: str`, `doc_id: str \| None`, `tag: str \| None`, `keyword: str \| None` | 指定或聚合全部 OpenAPI 文档的接口目录，可按 tag/keyword 过滤 | `ProjectContextReader.get_version_docs` |
| `get_openapi_endpoint` | `proj_ver: str`, `method: str`, `path: str`, `doc_id: str \| None` | 单接口完整定义（合并参数、请求/响应、有效鉴权与引用 Schema） | `ProjectContextReader.get_version_docs` |
| `get_section_tree` | `section_id: str \| None = None` | 目录树节点列表（含测试点最新修订号与状态） | `LibraryReader` |
| `get_testpoint_detail` | `testpoint_id: str`, `revision_ver: int \| None = None` | 测试点指定修订的名称、描述、状态与实现声明 | `LibraryReader` |
| `get_implementation_files` | `testpoint_id: str`, `revision_ver: int` | 该修订的实现文件路径到代码文本映射 | `LibraryReader` |
| `get_run_detail` | `run_id: str` | 某次任务执行的汇总统计及各修订的状态与 `output` 输出 | `RunReader` |

### 文档工具返回契约

*   `list_version_docs`：版本不存在报 `PROJECT_VERSION_NOT_FOUND`。
*   `get_version_doc`：版本不存在报 `PROJECT_VERSION_NOT_FOUND`，`doc_id` 不存在报 `DOCUMENT_NOT_FOUND`；`requirements` 等说明性文档返回完整 `text`，只有历史遗留超长文档超过 `docs_char_limit` 时附 `"truncated": true` 标记；`openapi` 文档返回 `doc_id`、`name`、`endpoint_count` 与“改用接口工具”的提示。
*   `list_openapi_endpoints`：返回 `proj_ver`、`total_endpoints`、`documents`（每份含 `doc_id`、`doc_name`、`spec_version`、`servers`、`security_schemes`、`endpoint_count`）与 `endpoints`（每条带 `doc_id`、`doc_name`、`method`、`path`、`summary`、`operation_id`、`tags`、`deprecated`）。指定 `doc_id` 时只解析该文档；文档不是 `openapi` 报 `INVALID_ARGUMENT`；版本没有 OpenAPI 文档报 `OPENAPI_NOT_FOUND`；全部无法解析报 `INVALID_OPENAPI`。
*   `get_openapi_endpoint`：指定 `doc_id` 时直接查该文档；省略时扫描全部 OpenAPI 文档。命中 1 条返回完整定义（附 `doc_id`、`doc_name`）；命中 0 条报 `ENDPOINT_NOT_FOUND`；命中多条报 `AMBIGUOUS_ENDPOINT` 并列出候选 `doc_id`/`doc_name`，要求带 `doc_id` 重试。`operation` 已合并 path 级与 operation 级 `parameters`；`effective_security` 在 operation 显式声明 `security`（含空列表）时覆盖全局；`schemas` 按 JSON Pointer 去重收集本地 `$ref` 定义且能防循环。序列化超过 `docs_char_limit` 时附 `"truncated": true`。

## 可选工具

`run_trial(testpoint_id, revision_ver)` 在装配了与执行器同一套 `TrialRunner` 端口时会话内可用：它同步试跑一条修订，返回该次试跑的 `status`、`output` 与 `duration_ms`，结果不进入结果系统。未装配该端口时不挂载这个工具。

## 需审批写工具（拦截为 Operation）

模型调用以下工具时被拦截为 `Operation`。前端根据 `operation.kind` 与 `operation.payload` 渲染待审批卡片；用户提交 `ResolveOperations` 的 `approve` 决议时，按下列规则映射到 `LibraryWriter`（用例库）或 `TaskWriter`（任务规划）：

### 1. `create_section`

*   **载荷（`payload`）**：
    *   `parent_id: str | None`（父目录 ID；创建根目录时省略或传 JSON `null`，不要传字符串 `"null"`）
    *   `name: str`（目录名称）
*   **审批动作**：调用用例库 `CreateSection(actor_id, project_id, parent_id, name)`。
*   **成功回执（`result`）**：`{"node_id": "..."}`。

### 2. `add_testpoint`

*   **载荷（`payload`）**：
    *   `section_id: str`（所属目录 ID）
    *   `proj_ver: str`（针对的项目版本）
    *   `name: str`（测试点名称）
    *   `description: str`（测试点详细描述与验证步骤）
*   **审批动作**：在目标目录下创建测试点并写入初始描述（对应 `AddTestPoint` 及初始修订描述设置，产出草稿态修订）。
*   **成功回执（`result`）**：`{"testpoint_id": "...", "revision_ver": ...}`。

### 3. `revise_testpoint`

*   **载荷（`payload`）**：
    *   `testpoint_id: str`（已有测试点 ID）
    *   `proj_ver: str`（本次修订针对的项目版本）
    *   `name: str`（修订后的名称）
    *   `description: str`（修订后的描述）
*   **审批动作**：调用用例库 `ReviseTestPoint(actor_id, testpoint_id, proj_ver, RevisionDetail(name, description))` 产生新的草稿修订。
*   **成功回执（`result`）**：`{"testpoint_id": "...", "revision_ver": ...}`。

### 4. `set_implementation`

*   **载荷（`payload`）**：
    *   `testpoint_id: str`
    *   `revision_ver: int`（目标草稿修订号）
    *   `implementation: dict`（遵循 [contracts/implementation-spec.md](../../contracts/implementation-spec.md)；`kind` 缺省 `pytest`、`inputs` 缺省 `["base_url"]`，`source` 可由 `files` 自动生成，模型不必自己计算内容哈希；被测地址从环境变量 `STSD_BASE_URL` 读取）
    *   `files: dict[str, str]`（包内相对路径到文件内容的映射）
*   **审批动作**：调用用例库 `SetImplementation(actor_id, testpoint_id, revision_ver, implementation, files)` 整包写入草稿修订。
*   **成功回执（`result`）**：`{"testpoint_id": "...", "revision_ver": ...}`。

### 5. `create_task`

*   **载荷（`payload`）**：
    *   `proj_ver: str`（任务针对的项目版本）
    *   `title: str | None`（可选标题）
*   **审批动作**：调用任务规划 `CreateTask(project_id, project_version, title)` 创建草稿任务。
*   **成功回执（`result`）**：`{"task_id": "...", "status": "DRAFT"}`。

### 6. `add_task_items`

*   **载荷（`payload`）**：
    *   `task_id: str`（草稿任务 ID）
    *   `pins: dict[str, int]`（由模型的 `items` 数组规范化而来，形如 `{testpoint_id: revision_ver}`；每个测试点都必须钉选已冻结修订）
*   **审批动作**：调用任务规划 `AddItems(project_id, task_id, testpoint_ids, pin_versions)`。任务已锁定、修订不是已冻结版本等情况会作为逐条 `rejected` 返回，不中断审批。
*   **成功回执（`result`）**：`{"task_id": "...", "rev": ..., "added": [{"testpoint_id": "...", "revision_ver": ..., "name": "..."}], "rejected": [{"testpoint_id": "...", "reason": "..."}]}`。
