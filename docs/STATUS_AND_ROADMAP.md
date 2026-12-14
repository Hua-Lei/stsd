# 实现状态 & Roadmap


## 代码库状况

1. access、library、task 基本成型
2. 用例库的实现声明、内容寻址文件存储、`SetImplementation` / `get_implementation_files` 已落地
3. 执行器的 Job 队列、worker 循环、本地子进程与 Docker SDK 沙箱、pytest 平台适配器已落地；装配收进 `bootstrap`
4. 执行器的 TaskReader 已由规划子模块的 `get_task_detail` 适配；真实 Docker 环境尚未验证；结果系统已订阅 `TaskExecCompleted`，Task 启动事件已接通
5. FastAPI HTTP 入口层已落地：Access、用例库、Task、执行器与结果的读写路由，操作者头与统一错误响应
6. Agent 模块已落地：会话与操作状态机、只读工具循环与写工具拦截审批、上下文引用装配、OpenAI 兼容模型适配、SSE 路由与跨模块集成适配

## Roadmap

- [x] 测试点实现声明与文件存储（library）
- [x] 执行器核心：队列、租约、worker、本地/Docker SDK 沙箱、pytest 适配器
- [ ] 执行器：真实 Docker 验证
- [x] TaskStarted 订阅与启动接通
- [x] 结果持久化
- [ ] 结果分析（人工研判、缺陷报告、按需模型辅助、单条 Markdown 导出与运行级 AI 分析报告已落地；Agent 会话内失败分析待接入）
- [x] HTTP 入口层（FastAPI）
- [x] Agent 模块接入
- [ ] Agent：真实模型联调与提示词调优
