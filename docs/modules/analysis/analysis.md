# 失败研判模块规格

人工依据模型分析和执行证据，把一条未通过的执行结果归因为产品缺陷、用例错误或环境问题；产品缺陷分类下保存缺陷报告并可追加回归验证记录。本文约定对外规则与数据形状，内部设计收在 `stsd.task.analysis` 的模块 docstring。

## 记录

一条研判对应 `(run_id, testpoint_id, revision_ver)` 唯一确定的一条执行结果。研判引用结果模块已保存的事实，不重新判断执行结论。

必填身份与快照：

* `project_id`、`run_id`、`task_id`
* `testpoint_id`、`revision_ver`、`testpoint_name`
* `result_status`、`project_version`、`target_base_url`、`task_name`

人工内容：

* `category`：`product_defect`、`case_error`、`environment_issue`，草稿阶段可为空
* `basis`：判定依据
* `suggested_category`、`model_analysis`：模型建议与分析，可选
* `evidence`：判据引用列表
* `expected`、`actual`、`repro_steps`、`environment`：产品缺陷报告字段

回归验证：

* `verifications`：追加在已确认产品缺陷上的回归验证记录列表（`RegressionVerification`），每条包含 `verification_id`、`verify_run_id`、`verify_task_id`、`verify_project_version`、`verify_env_name`、`verify_target_version`、`verify_target_base_url`、`verify_revision_ver`、`verify_result_status`、`conclusion`、`note`、`verified_by`、`verified_at`。追加验证不修改已确认的缺陷报告正文。

状态只有 `draft` 与 `confirmed`。确认后记录冻结，修改前必须撤回确认。

## 证据引用

证据只保存引用和人工补充的短文本，HTTP 正文仍按需从结果接口读取：

| `kind` | 含义 | 必要字段 |
| --- | --- | --- |
| `check` | 子检查项 | `check_name` 或 `label` |
| `http_trace` | 同一条结果下的 HTTP 现场 | `trace_index` |
| `output` | 原始输出片段 | `excerpt` |
| `manual` | 人工补充说明 | `note` |

## 写操作

* `CreateAnalysis(project_id, actor_id, run_id, testpoint_id, revision_ver, ...)`：创建草稿。服务端从结果读端口确认结果存在且属于当前项目，并写入展示快照。
* `UpdateAnalysis(project_id, actor_id, analysis_id, ...)`：整包替换草稿内容。已确认的记录拒绝修改。
* `ConfirmAnalysis(project_id, actor_id, analysis_id)`：确认研判。已确认时重复确认视为成功。
* `ReopenAnalysis(project_id, actor_id, analysis_id)`：撤回确认，回到草稿。
* `AddRegressionVerification(project_id, actor_id, analysis_id, run_id, note?)`：为已确认的产品缺陷登记一次回归验证。校验目标 `run_id` 存在且属于当前项目、包含同一 `testpoint_id` 的结果，且未重复绑定该 `run_id`。复测状态与结论由服务端根据真实执行结果计算（`passed` → `fixed`，`failed`/`error` → `still_failing`，其余 → `inconclusive`），不接受调用方手填。

## 读接口

* `GetAnalysis(project_id, analysis_id)`：返回研判详情、证据引用、可选缺陷报告、`verifications` 列表及可选导出结果/错误（`export`、`export_error`）。
* `ListAnalyses(project_id, run_id?, task_id?, category?, status?, limit?)`：按项目过滤，默认按最近修改排序；`limit` 默认 `50`，取值范围 `1..1000`。
* `GetDefectReport(project_id, analysis_id)`：返回缺陷报告；非产品缺陷报 `NOT_A_DEFECT`。

## 模型辅助

`AssistAnalysis(project_id, actor_id, run_id, testpoint_id, revision_ver)` 读取一次执行结果的输出、检查项、HTTP 流量摘要和测试点描述，调用当前成员配置的模型，返回分类建议、判定依据、分析文本以及可选的缺陷草稿建议（`expected`、`actual`、`repro_steps`、`environment`）；不保存研判记录，也不替用户确认分类。

模型只在用户显式请求时调用。未配置模型或模型返回不可用时，按模型错误处理，不产生研判记录。

## 导出

`ExportAnalysis(project_id, actor_id, analysis_id)` 把一条研判渲染为 Markdown 写入 `STSD_EXPORT_ROOT/triage/{project_id}/`。一条研判对应一个文件，重复导出覆盖同一文件。

`ConfirmAnalysis` 成功后自动执行一次导出；导出失败不回滚确认，确认结果通过 `export` 或 `export_error` 告知调用方。手动导出失败报 `EXPORT_FAILED`。

Markdown 包含 YAML front matter、概览、研判结论、可选的模型分析、产品缺陷报告、选中的执行证据和导出信息。证据只包含研判时选中的条目及对应正文，不复制整次运行的其他结果。

## 运行级 AI 分析报告

运行级报告以一次执行为单位，每个 `run_id` 保留最近生成的一份 Markdown 报告及其引用的研判指纹。

* `GetRunReportStatus(project_id, run_id)`：返回需要研判的结果数、已确认数、未完成清单（`reason` 为 `missing` 或 `draft`）、是否有报告以及报告是否过期。
* `GenerateRunReport(project_id, actor_id, run_id)`：要求全部 `failed`、`error`、`not_run` 结果都有已确认研判，否则报 `TRIAGE_INCOMPLETE` 且不调用模型；携带执行快照（含 `env_name`、`target_version`）和通过可选 `VersionScopeReader` 端口读取的 `VersionScopeSnapshot`（本轮范围、排除项与需求覆盖统计）调用模型生成 Markdown，并在报告末尾追加范围与覆盖附录，覆盖该运行已有的报告。
* `GetRunReport(project_id, run_id)`：返回保存的报告内容和文件名；没有报告报 `RUN_REPORT_NOT_FOUND`。

研判被撤回或修改后仍允许读取和导出旧报告；此时报告判定为过期，返回内容前附过期标注。前端下载的 AI 分析报告文件为 `.md`。

## 规则

1. 只有 `failed`、`error`、`not_run` 的结果允许研判；`passed` 报 `RESULT_NOT_TRIAGEABLE`。
2. 同一条结果最多一条研判记录。
3. 确认要求 `category` 与 `basis` 非空。
4. `product_defect` 确认时还要求 `expected`、`actual`、`repro_steps`、`environment` 与至少一条证据非空。
5. 版本取创建时的运行快照，不在研判记录里改写。
6. 环境先保存为可编辑文本，默认使用运行快照的 `target_base_url`。
7. 项目删除时研判记录一并清理。
8. 只有 `confirmed` 状态的 `product_defect` 研判允许登记回归验证；同一研判对同一 `run_id` 最多登记一次；回归结论由服务端按真实执行结果计算，不接受调用方手填，且追加验证不修改已确认的缺陷报告正文。
9. 追加回归验证记录会更新研判的 `updated_by` 与 `updated_at`，进而影响运行级报告的新鲜度判定。

## 错误

错误码定义在 `domain/errors.py`。入口层依赖的区分只有三类：不存在的资源码以 `_NOT_FOUND` 结尾（`ANALYSIS_NOT_FOUND`、`RESULT_NOT_FOUND`、`RUN_NOT_FOUND`、`RUN_REPORT_NOT_FOUND`）；`DUPLICATE_ANALYSIS`、`DUPLICATE_VERIFICATION`、`RESULT_NOT_TRIAGEABLE`、`ANALYSIS_CONFIRMED`、`TRIAGE_INCOMPLETE` 表示状态冲突；`DEFECT_REPORT_INCOMPLETE`、`NOT_A_DEFECT` 表示入参不满足研判规则。模型或文件导出失败归为服务端错误。
