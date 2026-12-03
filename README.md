# STSD Demo

LLM 辅助的 Web API 测试管理平台。模块划分与规格见 [docs/](docs/)。

## 运行

```bash
uv run python -m stsd.api
```

服务默认监听 `127.0.0.1:8000`，接口文档在 `/docs`；监听地址、端口和数据库分别由 `STSD_API_HOST`、`STSD_API_PORT`、`STSD_DB_URL` 指定。

Agent 模块通过 OpenAI 兼容的 Chat Completions 接口调用模型：`STSD_LLM_MODEL` 指定模型（未配置时 Agent 请求返回 `LLM_PROVIDER_ERROR`，其余模块不受影响），`STSD_LLM_BASE_URL` 与 `STSD_LLM_API_KEY` 可选，`STSD_LLM_TIMEOUT` 是单次调用超时。推理步数与上下文阈值由 `STSD_MAX_STEPS`、`STSD_INLINE_REFERENCE_LIMIT`、`STSD_DOCS_CHAR_LIMIT`、`STSD_TOOL_OUTPUT_CHAR_LIMIT` 控制；`STSD_STALE_TURN_SECONDS` 决定中断轮次的回收阈值。
