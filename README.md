# STSD（Smart Test Scenario Director）

《软件开发过程与技术》期末小组项目 · **第 3 组（B 赛道）** —— 大模型辅助的 Web API 测试管理平台。

STSD 面向 HTTP Web API 测试全流程，提供“需求与接口文档录入 → 范围与排除项定义 → LLM 辅助生成测试点与脚本草稿 → 人工审核冻结 → 真实执行与确定性判定留证 → 失败三分类研判与缺陷报告 → 同用例回归复测”的完整闭环。

平台定位为 **LLM 辅助** 而非全自动黑盒判断：模型负责阅读文档、提炼测试点、起草脚本、分析版本差异和解释失败；断言判定由确定性代码负责；入库、执行与缺陷确认均须经人工把关。执行引擎除核心 `pytest`（功能/接口测试，支持批量执行与常驻预热 worker）外，还扩展支持 `k6`（性能/压测指标采集与展示）。

---

## 小组信息与冻结版本

| 项目 | 内容 |
| --- | --- |
| 课程 / 赛道 | 《软件开发过程与技术》 / **B 赛道（大模型辅助 Web API 测试平台）** |
| 小组编号 | **第 3 组** |
| 当前主干基线 | commit `c28c31c`（2026-12-28） |
| 正式冻结 Tag | `[待 W16 按公告冻结后回填，例如 v1.0-freeze]` |
| 正式冻结 Commit | `[待冻结后回填]` |
| 制品 SHA-256 | `[待冻结后回填]` |
| 依赖锁定文件 | 后端：[pyproject.toml](pyproject.toml)、[uv.lock](uv.lock)；前端：[frontend/package.json](frontend/package.json)、[frontend/package-lock.json](frontend/package-lock.json) |
| 接口契约快照 | [delivery-doc/openapi.json](delivery-doc/openapi.json)（OpenAPI 3.1.0，57 路径 / 76 操作） |

### 小组成员与分工

| 成员 | 角色 | 主要负责方向 |
| --- | --- | --- |
| 雷航 | 项目负责人、架构与配置管理 | 六边形架构与共享层、`access`/`library`/`executor`/`agent` 核心模块、Docker 部署、Bearer JWT 与动态鉴权、`k6` 扩展引擎、项目设置 UI 与提示词优化 |
| 何炎 | 任务、结果与测试负责人 | `task`/`results`/`analysis` 子域、失败研判/缺陷报告/回归验证与运行级 AI 报告、B01 范围覆盖、性能优化（预热 worker/批量执行）、覆盖与差异 Agent 工具、内网兼容与周报汇总 |
| 李嘉琪 | 前端与 API 负责人 | 首版前端框架与交互、用例库与 `pytest` 编辑页面、Agent 会话与模型配置界面、端到端试用反馈 |
| 李瑞修 | AI 运行时调研与评审成员 | 早期文档契约设计、AI 运行时与开源测试平台调研、全链路评审试用、A 组配对共测 |
| 王翔 | 文档与测试成员 | 测试平台调研、多环境/任务执行/回归手工测试与边界异常记录、A 组配对共测 |

> 学号、邮箱或个人贡献索引页链接：何炎见 [delivery-doc/个人贡献索引-何炎.md](delivery-doc/个人贡献索引-何炎.md)（≤1 页）；其余 4 位成员待 W16 补齐。

---

## 当前验收状态与已知限制

> **核心结论**：B01–B08 平台代码链路与本地自动化测试已就绪，但**尚缺冻结版本在教师标准对象（≥12 条获批用例、正确基线 + 4 个缺陷变体）上的同版实测证据与正式《测试报告》，当前暂不能判定课程验收通过**。冻结前以 **B08 标准对象同版验证与《测试报告》** 为唯一主线，不再新增非阻塞扩展功能。

- **版本冻结与测试对齐规则**：正式冻结采用 **annotated tag**（拟命名 `final-v1.0`），测试记录、路演演示与现场验收严格对应同一 tag；冻结前旧提交上的自测“通过”**不自动延续**到新版本。若冻结 tag 之后 `main` 仅合入文档微调，验收一律以冻结 tag 指向的 commit 为准。
- **已知限制**：
  1. B08 五项评价指标中“需求覆盖率”已由 `GET .../coverage` 自动计算，其余 4 项（候选可用率、缺陷检出率、报告准确率、正确基线误报数）暂未提供自动汇总接口，在《测试报告》中按原始分子/分母复算。
  2. `k6` 性能/压测引擎与任务/结果分组视图属于扩展与体验优化，**不替代** B01–B08 核心评价及 B-P01–B-P05（衡量 B 平台自身性能）。
  3. 干净容器部署/恢复演练、`STSD_RUNTIME=docker` 真实沙箱执行及 4 vCPU / 8 GiB 统一规格全量性能计时待冻结版同版补录。
  4. 开发机若开启 Windows 全局系统代理可能拦截测试子进程访问 `127.0.0.1` 的回环请求（如 `tests/executor/test_pytest_evidence.py`），复验请在无代理或干净容器环境运行。

---

## 快速启动

### 前置条件

- **容器部署（推荐 / B08 复现入口）**：Docker 与 Docker Compose（支持 `docker compose`）。
- **本地开发**：Python `>= 3.14`、`uv`、Node.js（含 `npm`）；`k6` 为可选（未预装时平台支持按需自动下载至本地缓存或改用 `grafana/k6` 容器镜像）。

### 方式一：Docker Compose 一键部署（发布版）

```bash
# 构建并启动前后端容器
docker compose up -d --build

# 查看后端日志
docker compose logs -f api

# 查看前端日志
docker compose logs -f web

# 停止容器
docker compose down
```

- **Web 前端入口**：`http://localhost`（Nginx 监听 80 端口并将 `/api` 反向代理至后端 `api:8000`）
- **健康检查**：`GET http://localhost/api/health`（容器内部 `http://127.0.0.1:8000/api/health`）
- **数据持久化**：宿主机 `./data/` 挂载到容器 `/data/`，存放 `stsd.db`、`files/`、`exec/`、`llm.json`。
- **干净环境重置**：先执行 `docker compose down`，备份或删除 `./data/` 目录后重新 `docker compose up -d --build`。
- **启用 Docker 沙箱执行（可选）**：默认使用容器内 `STSD_RUNTIME=local`（镜像已内置 `pytest` 与 `k6`）。如需让平台通过宿主机 Docker 隔离运行测试脚本，请取消 [docker-compose.yml](docker-compose.yml) 中 `STSD_RUNTIME`、`STSD_DOCKER_IMAGE`、`STSD_K6_DOCKER_IMAGE` 及 `/var/run/docker.sock` 挂载的注释。

### 方式二：本地开发模式

```bash
# 1. 安装并启动后端（默认监听 http://127.0.0.1:8000）
uv sync --frozen
uv run python -m stsd.api

# 2. 新开终端安装并启动前端（默认 http://localhost:5173，/api 自动代理到 127.0.0.1:8000）
cd frontend
npm ci
npm run dev
```

- **首次使用**：打开前端登录页，使用邮箱和密码注册账号并登录，即可创建项目（支持多用户协作与项目成员隔离）。
- **局域网访问**：后端设置 `STSD_API_HOST=0.0.0.0`，前端执行 `npm run dev -- --host`（或直接使用 Docker Compose）。前端已兼容非 HTTPS 局域网环境下的 ID 生成与剪贴板复制。
- **常用校验命令**：
  - 后端测试：`uv run pytest`（如宿主存在系统代理拦截本地回环请求，请在无代理环境下复验 `tests/executor/test_pytest_evidence.py`）
  - 前端检查：`cd frontend && npm run typecheck && npm run lint && npm run build`

---

## 配置说明

后端配置通过环境变量（统一前缀 `STSD_`）注入，定义见 [backend/stsd/config.py](backend/stsd/config.py)。

### 存储与路径

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `STSD_DB_URL` | `sqlite:///stsd.db` | SQLAlchemy 数据库连接（SQLite 文件默认启用 WAL、`busy_timeout=5000`） |
| `STSD_FILE_ROOT` | `.stsd/files` | 用例实现文件内容寻址存储目录（Docker 中为 `/data/files`） |
| `STSD_EXPORT_ROOT` | `.stsd/exports` | 失败研判与缺陷报告 Markdown 导出根目录 |
| `STSD_WORK_ROOT` | `.stsd/exec` | 执行器沙箱临时工作目录（Docker 中为 `/data/exec`） |

### 服务监听与平台鉴权

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `STSD_API_HOST` | `127.0.0.1` | 后端 HTTP 监听地址（容器与局域网模式设为 `0.0.0.0`） |
| `STSD_API_PORT` | `8000` | 后端 HTTP 监听端口 |
| `STSD_AUTH_SECRET` | 进程级随机生成 | HS256 Bearer JWT 签名密钥；未设置时每次重启失效，部署环境务必显式配置 |
| `STSD_AUTH_TTL_SECONDS` | `86400` | 平台登录令牌有效期（秒） |

### 执行器与沙箱

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `STSD_RUNTIME` | `local` | 执行运行时：`local`（本地子进程/预热 worker）或 `docker` |
| `STSD_DOCKER_IMAGE` | `python` | Docker 模式下 `pytest` 基础镜像 |
| `STSD_DOCKER_NETWORK` | 无 | Docker 模式下可选容器网络名称 |
| `STSD_HTTP_TIMEOUT` | `4.0` | 执行器/测试默认单次 HTTP 超时（秒） |
| `STSD_REVISION_TIMEOUT` | `300.0` | 单条修订执行超时上限（秒） |
| `STSD_LEASE_SECONDS` | `600.0` | 后台任务执行租约时长（秒） |
| `STSD_POLL_INTERVAL` | `0.2` | 执行队列轮询间隔（秒） |
| `STSD_WORKER_CONCURRENCY` | `2` | 后台执行并发 worker 数 |

### `k6` 性能测试扩展

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `STSD_K6_BIN` | `k6` | 本地 `k6` 可执行文件名或路径 |
| `STSD_K6_DOCKER_IMAGE` | `grafana/k6` | Docker 模式下 `k6` 镜像 |
| `STSD_K6_MAX_VUS` | `100` | 单次 `k6` 压测允许的最大虚拟用户数 |
| `STSD_K6_MAX_DURATION_SECONDS` | `120.0` | 单次 `k6` 压测允许的最大持续时长（秒） |
| `STSD_K6_AUTO_DOWNLOAD` | `true` | 本地未找到 `k6` 时是否自动下载缓存 |
| `STSD_K6_CACHE_DIR` | `.stsd/tools/k6` | `k6` 自动下载本地缓存目录 |
| `STSD_K6_DOWNLOAD_BASE_URL` | `https://github.com/grafana/k6/releases/download` | `k6` 下载源地址 |

### 模型服务与 Agent 运行时

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `STSD_LLM_PROTOCOL` | `openai` | 模型协议：`openai` 或 `anthropic` 兼容接口（须支持 tool calling） |
| `STSD_LLM_BASE_URL` | 无 | 模型服务 API 地址 |
| `STSD_LLM_API_KEY` | 无 | 模型服务密钥（**切勿提交至 Git**） |
| `STSD_LLM_MODEL` | 空 | 默认模型名称 |
| `STSD_LLM_TIMEOUT` | `30.0` | 单次模型请求超时上限（秒） |
| `STSD_LLM_MAX_TOKENS` | `4096` | 单次模型输出 token 上限 |
| `STSD_LLM_CONFIG_PATH` | `.stsd/llm.json` | 运行时模型配置持久化路径；**前端页面保存的配置优先于环境变量初值** |
| `STSD_MAX_STEPS` | `10` | Agent 单轮工具调用步数上限 |
| `STSD_INLINE_REFERENCE_LIMIT` | `5` | 内联引用条数上限 |
| `STSD_DOCS_CHAR_LIMIT` | `20000` | 文档内联读取字符上限 |
| `STSD_TOOL_OUTPUT_CHAR_LIMIT` | `4000` | 工具输出截断字符上限 |
| `STSD_STALE_TURN_SECONDS` | `300.0` | Agent 异常中断轮次自动解锁恢复阈值（秒） |

> **安全提示**：严禁将真实模型 API Key、`STSD_AUTH_SECRET`、被测系统密码或私密测试账号写入仓库。平台在返回 HTTP 环境配置与 `HttpTrace` 证据时会对敏感字段及请求/响应头自动脱敏。

---

## 演示路径（B01–B08 端到端走查）

### 演示前准备

| 准备项 | 值 / 占位符 |
| --- | --- |
| 平台访问地址 | `http://localhost`（Docker）或 `http://localhost:5173`（开发模式） |
| 平台演示账号 | `[待回填测试账号邮箱/密码，或首次启动后现场注册]` |
| 被测标准对象地址（正确基线 & 4 个缺陷变体） | `[待回填教师授权 target base_url 及 target_version]` |
| 被测系统测试账号 / 重置接口 | `[待回填被测账号与数据重置方式]` |
| 模型服务配置 | 登录平台 → 模型设置页填写 OpenAI / Anthropic 兼容 `base_url`、`model`、`api_key` |
| 预置演示数据 / 脚本 | `[待回填演示项目名称、12+ 获批用例清单及清理说明]` |

### 核心操作步骤

1. **项目、版本与本轮范围（B01）**：创建项目 → 新建项目版本并上传需求文档（`requirements`）与接口说明（`openapi`）→ 配置本轮测试范围与排除项（`VersionScope`）→ 在「项目设置」配置目标环境（`target_version`、`base_url`、`auth_profiles` 多角色动态鉴权、`before_run`/`after_run` 清理钩子）。
2. **模型生成计划/用例与人工审改（B02）**：进入 Agent 会话，让模型读取版本文档与 OpenAPI 生成测试点及 `pytest` 实现草稿 → 在待审批操作列表中勾选批准写入 → 核对需求关联、来源（`manual`/`ai`/`ai_edited`）、模型/提示版本与人工改动留痕，试跑草稿并按需修改。
3. **人工审核冻结与锁定任务（B03）**：将审核通过的修订冻结（`frozen`，不可撤销）→ 新建任务清单、选择目标环境、加入已冻结修订并点击「锁定」（固化 `(testpoint_id, revision_ver)` 与环境配置快照）。
4. **真实执行与证据复核（B04、B05）**：启动已锁定任务 → 在「任务与结果」页（任务按项目版本分组、执行记录按所属任务分组、单次执行结果按失败优先分组折叠，支持切换平铺列表）查看逐项判定 `checks`、脱敏 `HttpTrace`、四分类归因（业务成功/业务拒绝/超时/连接失败）及 `after_run` 清理结果；可选补充演示 `k6` 压测及 `PerfMetricsPanel` 指标展示。
5. **失败研判、缺陷确认与导出（B06）**：在失败结果明细中按需调用「模型辅助分析」（建议与分析独立保存，不改变原始判定）→ 人工选择三分类（产品缺陷/用例错误/环境问题），填齐判定依据、预期、实际、重现步骤、环境与引用证据 → 确认研判（自动导出 Markdown）→ 全部失败确认后可生成运行级 AI 分析报告。
6. **同用例回归复测与对比（B07）**：切换至修复版或正确基线环境，复用同一获批冻结修订发起回归任务 → 在「运行对比」中查看 `fixed`/`regressed`/`still_failing` 及检查项/性能差异 → 在已确认产品缺陷下登记回归验证记录（由服务端自动计算结论）→ 可选演示 Agent 跨版本差异影响分析。
7. **独立复现与效果核对（B08）**：查看项目版本需求覆盖统计（`/coverage`），验证服务重启或干净容器部署后历史运行与原始证据持续可查。

### 12 分钟路演时间分配参考

- **项目介绍（3 分钟）**：问题背景、B 赛道核心定位（LLM 辅助 + 确定性判定 + 人工闸口）、六边形架构与技术亮点。
- **冻结版实操演示（5 分钟）**：按上述 B01 → B07 主链路串联演示（提前备好已配置环境与部分结果作为兜底）。
- **评委问答（4 分钟）**：围绕审核不可变性、脱敏留证、回归追溯、性能优化与已知局限作答。

---

## 交付材料与文档索引

对照课程《B 赛道验收要求》第 3 节全部 11 类交付制品：

| 序号 | 交付制品 | 仓库位置 / 占位符 | 状态 |
| --- | --- | --- | --- |
| 1 | 项目计划书 | [delivery-doc/项目计划书.md](delivery-doc/项目计划书.md) | 已更新至 v2.2（保留 v1 原计划与变更记录） |
| 2 | 需求规格说明书 | [delivery-doc/需求规格说明书.md](delivery-doc/需求规格说明书.md)（配套 [openapi.json](delivery-doc/openapi.json)） | 已更新至 v2.2 |
| 3 | 系统设计文档 | [docs/domain-model.md](docs/domain-model.md)、[docs/api.md](docs/api.md)、[docs/contracts/](docs/contracts/README.md)、[docs/modules/](docs/README.md) | 已具备（按模块拆分维护） |
| 4 | 测试计划 | `[待补：delivery-doc/测试计划.md]` | 待 W16 补充独立文档 |
| 5 | 测试报告（含 12 例、基线+4 变体、共测、性能、UAT） | `[待补：delivery-doc/测试报告.md]`（将按 B01–B08 编号组织并直链原始请求/响应/判定/回归证据；性能脚本位于工作区 `performance_test/`） | 冻结前唯一主线（待补） |
| 6 | 源代码 | 仓库根目录（当前基线 `c28c31c`，锁定文件见上方） | 已具备（待打冻结 Tag） |
| 7 | 完整可运行的系统软件（发布版） | [docker-compose.yml](docker-compose.yml)、[Dockerfile.backend](Dockerfile.backend)、[frontend/Dockerfile](frontend/Dockerfile) | 已具备（待冻结版干净环境核验） |
| 8 | 部署与恢复说明及验证记录 | 本文「快速启动」；`[待补：delivery-doc/部署与恢复验证记录.md]` | 待补至少一次真实部署/恢复演练记录 |
| 9 | 项目结项报告 | [delivery-doc/项目结项报告.md](delivery-doc/项目结项报告.md) | 冻结候选版（待回填实测数据与 Tag） |
| 10 | 过程记录、个人贡献索引与 AI 使用声明 | [weekly-report/](weekly-report/)（8 期周报，最新 [项目周报-20261228.md](weekly-report/项目周报-20261228.md)）、[docs/issue.md](docs/issue.md)、[delivery-doc/个人贡献索引-何炎.md](delivery-doc/个人贡献索引-何炎.md)、[delivery-doc/AI使用声明-何炎.md](delivery-doc/AI使用声明-何炎.md) | 周报与何炎个人材料已完成；其余 4 位成员贡献索引及全组汇总 AI 声明待补 |
| 11 | 团队汇报 PPT 与演示清单 | `[待补：delivery-doc/汇报PPT与演示清单]` | 待 W16 补交 |

### 设计与过程文档导航

- [docs/README.md](docs/README.md) —— 文档分层与编写约定
- [docs/domain-model.md](docs/domain-model.md) —— 模块划分与依赖方向
- [docs/api.md](docs/api.md) —— HTTP 通用路径、鉴权与错误响应约定
- [docs/contracts/README.md](docs/contracts/README.md) —— 跨模块实现声明与事件载荷契约
- [docs/modules/task/tasklist.md](docs/modules/task/tasklist.md) / [docs/modules/task/results.md](docs/modules/task/results.md) / [docs/modules/analysis/analysis.md](docs/modules/analysis/analysis.md) —— 任务规划、执行结果与失败研判模块规格
- [delivery-doc/业务范围.md](delivery-doc/业务范围.md) —— 业务边界说明

---

## 12 月 31 日前收口自查清单（对照教师 2026-12-27 反馈）

- [ ] 根 README 已包含组号、成员、当前 commit/tag、启动、重置、演示账号和材料索引（*结构与索引已补全，正式 tag 与演示账号待回填*）
- [ ] 已打冻结 annotated tag（如 `final-v1.0`），测试、演示、验收都指向同一版本
- [ ] 计划、需求、设计、测试计划、测试报告可在仓库中打开（*计划、需求、设计已就绪；独立测试计划与测试报告待补*）
- [x] B 组已核对 B01–B08，未完成项已写明限制（*见上方「当前验收状态与已知限制」与 [delivery-doc/项目结项报告.md](delivery-doc/项目结项报告.md)*）
- [ ] 已完成一次干净环境启动、健康检查、数据重置和恢复/回滚，并留下记录
- [ ] 已完成配对共测记录（*实测已开展，待整理归档*）
- [ ] 每人已提交不超过 1 页的贡献索引（*已完成何炎 [个人贡献索引-何炎.md](delivery-doc/个人贡献索引-何炎.md)，其余 4 人待补*）
- [ ] 已提交 AI 使用声明（*已完成何炎 [AI使用声明-何炎.md](delivery-doc/AI使用声明-何炎.md)，全组汇总待补*）
- [x] 缺失周报已补齐（*已补交 [项目周报-20261228.md](weekly-report/项目周报-20261228.md)，W9–W16 共 8 期不断档*）
- [ ] 已准备路演 PPT 和演示账号
