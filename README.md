# STSD Demo

LLM 辅助的 Web API 测试管理平台。模块划分与规格见 [docs/](docs/)。

## 运行

```bash
uv run python -m stsd.api
```

服务默认监听 `127.0.0.1:8000`，接口文档在 `/docs`；监听地址、端口和数据库分别由 `STSD_API_HOST`、`STSD_API_PORT`、`STSD_DB_URL` 指定。
