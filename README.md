# STSD Demo

LLM 辅助的 Web API 测试管理平台。模块划分与规格见 [docs/](docs/)。


## 开发环境

```bash
uv run python -m stsd.api
```


## 服务端部署

### 构建并启动

```
docker compose up -d --build
```


### 查看后端日志

```
docker compose logs -f api
```

## 停止容器

```
docker compose down
```

