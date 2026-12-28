# Results 结果模块规格（stsd.task.results）

管理任务执行产生的不可变结果事实：订阅执行器发出的 `TaskExecCompleted` 事件，原样保存运行记录、逐条修订结果、子检查项、性能指标与按需读取的 HTTP 现场证据，并提供查询与两次运行对比。

## 概念

* `RunRecord`：一次任务执行的聚合记录，包含 `run_id`、`task_id`、`task_name`、`project_version`、`target_base_url`、`env_name`、`target_version`、`received_at` 以及有序的修订结果列表。
* `RevisionResultRecord`：单条修订的执行结果，包含 `position`、`testpoint_id`、`revision_ver`、`testpoint_name`、`status`、`output`、`duration_ms`、`checks`、`trace_count`、`outcome_kind`、`outcome_reason` 与可选 `perf_metrics`（如 `k6` 压测指标）。
* `HttpTrace`：单次 HTTP 交互现场证据，由平台适配器脱敏并限长后独立存储，列表与详情接口只返回 `trace_count`。

结果子模块只记录已发生的执行事实，不推断执行结论，历史记录只追加不覆盖。

## 写操作

* `RecordTaskResults(task_id, run_id, results, task_name?, project_version?, target_base_url?, env_name?, target_version?, testpoint_names?)`：唯一写入口。按 `run_id` 幂等（重复投递直接返回已有记录）；装配时可通过可选 `task_lookup` 补充任务标题、项目版本与修订标题快照；缺失 `outcome_kind` / `outcome_reason` 时按四分类规则补全；将 `http_traces` 写入独立证据表。

## 读接口

读接口返回不可变的读模型：

* `GetRun(run_id)`：返回 `RunView`（含运行摘要、`counts`、`outcome_counts` 及每条修订的 `RevisionResultView`，带 `checks`、`trace_count`、`outcome_kind`、`outcome_reason` 与可选 `perf_metrics`，不含 HTTP 正文）。
* `ListRuns(task_id?, limit?, task_ids?)`：`limit` 默认 `50`、范围 `1..1000`。返回 `RunSummary` 列表，通过 SQL 聚合统计计数而不加载结果明细；支持按项目可访问 `task_ids` 过滤。
* `GetRevisionTraces(run_id, testpoint_id, revision_ver)`：按需读取单条修订的 `HttpTrace` 列表；`run_id` 不存在报 `RUN_NOT_FOUND`，无证据返回空列表。
* `CompareRuns(base_run_id, target_run_id)`：按 `testpoint_id` 对齐两次不同运行，返回 `RunComparisonView`，包含汇总统计（`fixed`、`regressed`、`still_failing`、`still_passing`、`only_in_base`、`only_in_target`、`other`、`revision_changed`）、逐条 `check_diffs` 以及双侧均有 `perf_metrics` 时的 `perf_diff`。

## 事件

* 订阅 `TaskExecCompleted`，载荷与语义见 [../../contracts/events.md](../../contracts/events.md)。
* 不发出任何事件。

## 错误

所有错误继承 `ResultError` 并带稳定 `code`：

* `InvalidArgument`（`INVALID_ARGUMENT`）参数形状、取值范围或 `base_run_id == target_run_id` 不合法
* `InvalidEvent`（`INVALID_EVENT`）事件载荷不满足最小结构约束
* `RunNotFound`（`RUN_NOT_FOUND`）运行记录不存在

## 规则

1. `RecordTaskResults` 按 `run_id` 幂等，同一 `run_id` 重复保存返回首次写入的记录。
2. 历史运行与修订结果只追加不覆盖，不修改原始执行结论与证据。
3. 脱敏与体积截断由平台适配器负责，结果模块原样保存；`http_traces` 单独存表，仅通过 `GetRevisionTraces` 按需读取。
4. `CompareRuns` 要求 `base_run_id` 与 `target_run_id` 非空且不相同。
5. `ListRuns` 的 `limit` 必须位于 `1..1000`；当 `task_id` 为空且显式传入空 `task_ids` 时返回空列表。
