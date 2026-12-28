# 实现状态 & Roadmap

> 当前主干基线：`c28c31c`（2026-12-28，194 commits）。各模块对外契约见 [modules/](modules/) 与 [contracts/](contracts/README.md)，交付进度见 [delivery-doc/项目结项报告.md](../delivery-doc/项目结项报告.md)。

## 代码库状况

1. **核心域完整落地**：`access`、`library`、`task/{planning,results,analysis}`、`executor`、`agent`、`shared`、`integration`、`api`、`bootstrap` 已形成六边形分层并接入 FastAPI HTTP 入口（OpenAPI 3.1.0，57 路径 / 76 操作）。
2. **认证、范围与覆盖**：支持 HS256 Bearer JWT 登录认证与项目成员校验、多环境配置、`auth_profiles` 动态鉴权与预置账号自动注册、`VersionScope`（本轮范围/排除项）及需求覆盖率统计（`/coverage`）。
3. **双引擎执行与结果**：支持本地子进程/批量 pytest/常驻预热 worker 与 Docker SDK 沙箱；扩展合入 `k6` 性能/压测引擎（自动下载本地缓存、`grafana/k6` 容器镜像、`perf_metrics` 与 `PerfMetricsPanel`）；`HttpTrace` 脱敏留证、阶段感知四分类归因、多角色 `after_run` 隔离清理及 `RUN_ID` 保留绑定均已落地。
4. **研判与回归**：人工三分类研判、按需模型辅助（独立存储）、产品缺陷报告、Markdown 导出、运行级 AI 分析报告（含范围附录与过期标注）、回归验证记录（服务端计算结论）与运行差异对比均已落地。
5. **Agent 与前端体验**：多轮 tool calling、OpenAPI 分步读取、环境/范围/覆盖率/跨版本差异影响分析工具、提示词结构优化、写操作拦截与批量审批、SSE 15s 心跳、`/cancel` 解锁与 300s 断线自愈均已落地；前端已完成左侧 Tab 化项目设置重构、内网 HTTP 非安全上下文兼容，以及「任务与结果」页分组可折叠视图（任务按项目版本、执行记录按所属任务、单次执行结果按失败优先，支持分组/列表切换）。
6. **已知缺陷**：`docs/issue.md` 登记项已全部闭环。

## Roadmap

- [x] Access：用户/项目/成员/版本/文档、Bearer JWT 鉴权、`VersionScope` 与覆盖率
- [x] Library：目录与整树读取（`/library/tree/full`）、测试点线性修订、`pytest`/`k6` 实现声明与内容寻址存储、人工审核冻结
- [x] Task / Execution / Results：锁定快照、`TaskStarted`/`TaskExecCompleted` 闭环、批量 pytest 与预热 worker、`k6` 扩展、动态鉴权与清理、`HttpTrace` 与对比
- [x] Analysis：三分类研判、按需模型辅助、缺陷报告与 Markdown 导出、回归验证、运行级 AI 报告
- [x] Agent：分步读取、覆盖/差异工具、写操作批量审批、SSE 保活与中断自愈
- [x] 前端与兼容：TypeScript 工作区、Tab 化设置、任务/结果分组可折叠视图、内网 HTTP 兼容
- [x] 性能工程：SQLite WAL、SQL 聚合与索引、超时收敛及本地 `performance_test/` 自测套件
- [ ] 执行器：真实 Docker 沙箱（`STSD_RUNTIME=docker`）验证与干净环境部署/恢复演练记录
- [ ] 验收归档：教师标准对象 12+ 获批用例（正确基线 + 4 变体）原始记录、5 项评价指标最终计数与 A 组配对共测文档
- [ ] 性能复测：统一 4 vCPU / 8 GiB + 教师轻量目标（无代理）下全量跑通 `performance_test/run_all.py` 并归档 CSV/JSON
- [ ] W16 冻结交付：独立测试计划、终版测试报告、≤1 页个人贡献索引、AI 使用声明、12 分钟路演 PPT、冻结 Tag 与哈希回填
