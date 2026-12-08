# STSD Demo

LLM 辅助的 Web API 测试管理平台。模块划分与规格见 [docs/](docs/)。

## 运行

```bash
uv run python -m stsd.api
```

服务默认监听 `127.0.0.1:8000`，接口文档在 `/docs`；监听地址、端口和数据库分别由 `STSD_API_HOST`、`STSD_API_PORT`、`STSD_DB_URL` 指定。

Agent 模块可调用 OpenAI 兼容（Chat Completions）或 Anthropic 兼容（Messages）接口。协议、模型、地址、密钥与最大输出可在前端“设置 → AI 配置”中保存，写入服务端的 `.stsd/llm.json`（路径由 `STSD_LLM_CONFIG_PATH` 指定），下一轮对话生效；读取与写入接口是 `GET/PUT /api/llm/config`，密钥不会被读回。`STSD_LLM_PROTOCOL`、`STSD_LLM_MODEL`、`STSD_LLM_BASE_URL`、`STSD_LLM_API_KEY`、`STSD_LLM_TIMEOUT`、`STSD_LLM_MAX_TOKENS` 只是配置文件不存在时的初值；未配置模型时 Agent 请求返回 `LLM_PROVIDER_ERROR`，其余模块不受影响。推理步数与上下文阈值由 `STSD_MAX_STEPS`、`STSD_INLINE_REFERENCE_LIMIT`、`STSD_DOCS_CHAR_LIMIT`、`STSD_TOOL_OUTPUT_CHAR_LIMIT` 控制；`STSD_STALE_TURN_SECONDS` 决定中断轮次的回收阈值。
