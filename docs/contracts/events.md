# 事件载荷

事件表示"这件事已经发生"，由发布方的工作单元在 commit 成功之后发出。进程内实现是 `stsd.shared.events.MessageBus`，订阅者抛异常只记日志，不影响发布方。事件总线与事件载荷在 `stsd.shared.events`；`RevisionResult`、`CheckResult`、`HttpTrace` 等结果与留证值对象在 `stsd.shared.execution`。

## TaskStarted

Task 发出，执行器订阅。载荷是 `actor_id` 和 `task_id`。

事件不带任务内容。清单保存后不可变，里面只有已冻结的修订，执行时去读和此刻带上读到的是同一份东西；带内容只会让 Task 开始理解实现的形状、让事件体积随文件增长，换不来一致性。

## TaskExecCompleted

执行器发出，结果系统订阅。一个任务的全部修订都到终态之后发一次。

载荷是 `task_id`、`task_run_id`、`target_base_url`，以及按修订逐条列出的 `results`，每条带：

*   `testpoint_id`、`revision_ver` 标识是哪条修订
*   `status` 取 `passed`、`failed`、`error`、`not_run`
*   `output` 本次执行的原始输出：跑起来时是平台进程的输出，`not_run` 时是没跑起来的原因文本；长度由适配器截断，只留尾部
*   `duration_ms` 这条修订从开始执行到出结论的耗时
*   `checks` 平台无关的子检查项明细，没有平台提供时为空元组
*   `http_traces` HTTP 交互现场证据，没有平台提供时为空元组

`output` 是不透明文本：执行器不解析平台的报告格式，结果系统原样保存和展示。`checks` 与 `http_traces` 是留给结果系统的结构化留证，平台适配器负责脱敏与限长，结果系统不再二次加工。

四个状态必须分清。`failed` 是断言不通过，这是正常结论；`error` 是跑了但出错；`not_run` 是环境没建起来，根本没跑。

`task_run_id` 标识一次执行。一个任务能否重复启动还没定，带上它在不能重复的情况下是一个冗余字段，但在能重复的情况下是两次结果不混在一起的前提。

`target_base_url` 是本次执行的被测目标地址快照，取自执行时项目绑定里的 `base_url`；取不到时为空串。它不参与执行判断，只用于展示结果时说明跑的是哪个环境。

## 子检查项明细

`CheckResult` 是平台无关的子检查项结论：

*   `name` 子检查项名（pytest 用例名、断言项名、k6 check 名等）
*   `status` 取 `passed`、`failed`、`error`、`skipped`
*   `duration_ms` 子检查项耗时
*   `message` 失败/错误摘要与堆栈尾部，上限 4000 字符

pytest 平台用 pytest 原生 `--junitxml` 报告解析出 `CheckResult`，执行器不自定义报告格式。

## HTTP 现场证据

`HttpTrace` 是单次 HTTP 交互的现场证据：

*   `check_name` 归属的子检查项名；模块级或 setup 里发出的请求为空串
*   `method`、`url`、`status_code`
*   `request_headers`、`request_body`、`response_headers`、`response_body`
*   `duration_ms`、`error`

留证在平台适配器一侧完成脱敏与体积保护，结果系统原样保存：

*   请求/响应头键名小写后命中 `authorization`、`cookie`、`set-cookie`、`x-api-key`、`proxy-authorization`，或包含 `token`/`secret`/`password` 时，值替换为 `***REDACTED***`
*   单条请求/响应体上限 8192 字符，超出截断并附 `...[truncated]`
*   非文本/JSON 二进制体记为 `<binary N bytes>`
*   单条修订最多保留 100 条 trace

结果系统按 `(run_id, testpoint_id, revision_ver)` 把 `http_traces` 存进独立证据表；列表与详情接口只返回 `trace_count`，读取单条修订的证据时再按需取正文。
