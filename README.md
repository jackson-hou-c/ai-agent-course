## 日志与异常处理

本项目统一使用：

```text
Middleware
+
Exception Handler
+
Logger
+
trace_id

## AB实验小专家开发环境

复制环境变量模板并按本地环境修改：

```bash
cp .env.example .env
```

安装 API 和开发测试依赖：

```bash
uv sync --group dev
```

启动基础服务：

```bash
docker compose up -d postgres redis elasticsearch
docker compose ps
```

运行默认离线测试：

```bash
uv run pytest -q
uv run ruff check app/ab_expert app/rag_inference tests/unit tests/integration
```

运行依赖本地服务的集成测试：

```bash
RUN_INTEGRATION_TESTS=1 uv run pytest -m integration -q
```

执行数据库迁移和结构漂移检查：

```bash
uv run alembic upgrade head
uv run alembic check
```

C1 创建的 PostgreSQL 表覆盖消息与工单、问答历史、值班、Outbox、知识文档、
ACL、Parent-Child Chunk、pgvector Embedding、Query Log、Ingestion Run 和
Ragas 评估数据。

各部署角色按需安装可选依赖：

```bash
uv sync --extra rag --group dev
uv sync --extra ingestion --group dev
uv sync --extra inference --group dev
uv sync --extra evaluation --group dev
```

`inference` 依赖包含 Torch 和 FlagEmbedding，不建议与最小 API 镜像安装在同一环境。
