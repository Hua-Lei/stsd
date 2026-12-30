# AI 使用声明 — 雷航（第 3 组 · B 赛道）

**项目负责人、架构与配置管理**　Git 署名 `Hua`、`Hua184`　·　代码基线 [`6256117`](https://github.com/ecnu-soft/the-group-project-group-03/commit/6256117a8d76f4cd42fcd5ecf78ea483cfd461ca)　·　[个人贡献索引](个人贡献索引-雷航.md)

项目开发中使用 DeepSeek（作为主要 Coding Agent）辅助代码编写与局部重构，使用 Gemini 辅助架构评审、技术选型权衡与代码异味排查。早期的过程模型研究、脚本原型与大流程图共识、第二轮讨论的用例驱动与领域建模分析、小组分工统筹、顶层六边形架构与全栈工程底座拍板、跨模块边界定界及最终验证均由本人主导完成；未向仓库提交真实密钥或伪造测试数据。

## 一、过程模型研究与顶层架构设计

在写业务代码之前，本人先从第一性原理梳理了 LLM 辅助 API 测试的完整过程模型，并编写早期脚本原型（[`132a805`](https://github.com/ecnu-soft/the-group-project-group-03/commit/132a805743a310f950c04721eb10a08209a9b69e)）与组员分享，基于何炎参考绘制的项目大流程图。讨论中明确了三条贯穿全期的核心原则：在原始文档与可执行脚本之间必须设立“测试点”中间层与人工门控，用例形态直接决定执行器设计，以及按“核心闭环 → 变更补测 → 失败分析”划分推进优先级。

随后本人投入大量时间研究 DDD 与六边形架构，并在第二轮小组讨论中主导用例驱动分析与领域建模，统一了组内对项目基本认识、模块职责边界与分工协作的共识，据此主导将早期代码重构为 `access`、`library`、`task`、`executor`、`agent`、`integration`、`shared` 与 `bootstrap` 的模块化分层结构（[`d06c702`](https://github.com/ecnu-soft/the-group-project-group-03/commit/d06c702afb523af5ab166b99dc17f6899c6064c4)、[`e727299`](https://github.com/ecnu-soft/the-group-project-group-03/commit/e7272994db7421dfaf885c451e91746a1b1a4058)、[`cf141d9`](https://github.com/ecnu-soft/the-group-project-group-03/commit/cf141d90b471821e902e9a1c3ec9fec470864a5a)），并搭建 FastAPI HTTP 接口层、梳理前后端工程目录与前端 TypeScript 迁移（[`671f839`](https://github.com/ecnu-soft/the-group-project-group-03/commit/671f839d3ce470c896b4a3b4ab2b19e4a3866f6d)、[`345a179`](https://github.com/ecnu-soft/the-group-project-group-03/commit/345a1791b9fcdf082df3b94e062248566dde105b)）。AI 在此阶段仅作为方案推演和边界对照的讨论对象，核心模块划分、修订冻结不可变语义与端口方向均由人工审定，使后期近 200 次提交及多引擎扩展得以在清晰边界内推进。

## 二、核心开发中的 AI 辅助与人工取舍

进入具体模块开发与增量迭代后，由本人先明确端口契约与实施边界，再交由 DeepSeek 辅助起草代码，并在审查中多次拦截过度设计、硬编码和架构越界问题。

**否决执行器 `_LeaseKeeper` 独立续租线程**　AI 在 `executor` 初版及后续加固阶段两次引入或建议独立后台线程周期续租。本人审查后指出，在单进程 SQLite 场景下，旁路定时器线程既检测不出执行主线程卡死，又徒增数据库写锁竞争与线程维护成本，最终拍板彻底删除 `_LeaseKeeper` 并将默认 `lease_seconds` 调高至 `600.0`（[`7ec8fcd`](https://github.com/ecnu-soft/the-group-project-group-03/commit/7ec8fcd4dcb1309901c1a5ed0d7a0f7d4b6d5529)、[`9a41de0`](https://github.com/ecnu-soft/the-group-project-group-03/commit/9a41de08fcbe8abce6097f8438ed6dcf87d87661)）。

**纠偏 `shared/` 硬编码与跨模块越界**　AI 实现中一度出现 `Implementation = PytestImplementation` 类型硬编码、`kind` 散落多处匹配，以及把执行结果/留证对象混入 `events.py` 等问题。本人评审后要求改用 `Implementation(ABC)` 与 `__init_subclass__` 自动注册，将执行值对象独立拆分至 `shared/execution.py`，并清理早期混入共享层的任务契约（[`5854bfc`](https://github.com/ecnu-soft/the-group-project-group-03/commit/5854bfc76ca6bd62e935968777cdc8f35eeac54b)、[`dbdcab9`](https://github.com/ecnu-soft/the-group-project-group-03/commit/dbdcab9e55718b0de34122bfdca6fade1b00573e)）。

**拒绝迁移重型 Agent 框架，轻量补齐审批续跑**　针对早期审批后停在 `idle` 无法续跑的体验断层，曾评估是否切换至 LangChain / LangGraph。经权衡，LangGraph 的黑盒 Checkpointer 会破坏现有 `agent_operations` 关系表与短事务边界，最终坚持原生薄循环与纯逻辑状态机，仅以极少代码补齐 `resume_turn_stream` 流式续跑（[`9c9d9e0`](https://github.com/ecnu-soft/the-group-project-group-03/commit/9c9d9e0f0b04862d44864d142699850c3eca2b42)、[`2ed3855`](https://github.com/ecnu-soft/the-group-project-group-03/commit/2ed3855af3b1ac592d225bc1ac0d0c3806c49e97)）。

**定界被测系统状态隔离与 `k6` 扩展边界**　在被测系统状态管理上，拒绝侵入被测数据库的快照方案，按黑盒/灰盒边界收口为内置 `STSD_RUN_ID`/`STSD_TEST_PREFIX` 注入与可选 `before_run`/`after_run` 钩子，明确 `before_run` 失败熔断且 `after_run` 异常不覆盖主结果（[`0680432`](https://github.com/ecnu-soft/the-group-project-group-03/commit/068043262df702051826ec6a8d140d8c09307eaa)）。在扩展性能测试时，选型轻量单二进制且自带 `thresholds` 的 `k6`，并强制约束压测禁止录制逐条 HTTP Trace、仅存聚合指标，由平台层兜底并发与时长上限（[`ef28f7e`](https://github.com/ecnu-soft/the-group-project-group-03/commit/ef28f7e87f784eb0f0e5ee8fcd45e4fa17b1cd14)）。

**增量后期主动做减法与体验收口**　增量期按清单快速推进后，本人从实际使用视角发现项目顶栏控件碎片化、环境配置“弹窗套弹窗”以及 AI 研判/报告纯文本难读等问题，主动叫停堆砌并主导重构左侧分栏“项目设置”、四标签页环境编辑与结论先行的结构化报告 Prompt（[`e8444e7`](https://github.com/ecnu-soft/the-group-project-group-03/commit/e8444e736bce61f1baea136d3cf826fcd6077cb5)、[`16b06e5`](https://github.com/ecnu-soft/the-group-project-group-03/commit/16b06e582ee663e06d2cee9b5cdece1fa27f3725)）。

## 三、人工评审与独立验证

所有 AI 辅助生成的代码与重构均经人工核对边界条件并配合自动化测试和实机走查验证，不以单次生成结果直接入库。

| 核验对象 | 验证方法与结果 |
| --- | --- |
| 架构纯度与模块边界 | 运行 `tests/test_agent_core_purity.py` AST 守卫测试，验证 `agent/tools/` 拆包后核心逻辑零数据库与外部业务依赖，确认 `bootstrap.py` 无跨模块直删 ORM 表残留（[`9a41de0`](https://github.com/ecnu-soft/the-group-project-group-03/commit/9a41de08fcbe8abce6097f8438ed6dcf87d87661)）。 |
| 执行器、隔离钩子与 `k6` 引擎 | 运行 `tests/executor/test_sut_state_and_hooks.py`、`tests/executor/test_k6_platform.py` 与 `tests/executor/test_http_trace_redaction.py`，验证变量注入、钩子熔断兜底、脱敏留证及 `k6` 阈值解析全部通过。 |
| HTTP 层与双层鉴权 | 运行 `tests/test_api_auth.py`、`tests/shared/test_env_config.py` 与 `tests/executor/test_executor_auth.py`，验证接口路由契约、Bearer JWT 校验、敏感凭据脱敏保护及运行时动态鉴权注入。 |
| 前端配置收口与报告展示 | 执行 `npm run typecheck` 与 `npm run build` 确认零类型与构建错误；本地实机走查项目设置分栏、环境四标签页、Markdown 研判面板与 `k6` 指标对比卡片。 |
| 容器部署与恢复演练 | `Dockerfile.backend` 与 `docker-compose.yml` 编排已完成；真实 `STSD_RUNTIME=docker` 沙箱与干净环境恢复演练尚待 W16 冻结前实测补录。 |
