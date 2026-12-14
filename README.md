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

C2 提供当前用户历史与值班接口：

```text
GET  /api/v1/ab-expert/duty/current
POST /api/v1/ab-expert/duty/set
GET  /api/v1/ab-expert/history
POST /api/v1/ab-expert/history/summary
```

这些接口通过 `x-api-key`、`x-user-id`、`x-username` 和可选的
`x-user-role` 完成鉴权。普通用户只能读取本人历史，且只能把自己设置为
群值班；全局值班仅允许管理员设置。

本地写入一组可检查的 C2 演示数据：

```bash
uv run python -m scripts.seed_c2_demo
```

本地执行一次 C3 文档入库：

```bash
uv sync --extra rag --extra ingestion --group dev
uv run python -m scripts.demo_c3_ingest
```

该命令使用确定性测试向量，只验证入库链路。测试真实
`Worker → /embed → BGE-M3` 链路时，分别启动：

```bash
uv run uvicorn app.rag_inference.api:app --host 127.0.0.1 --port 8001
```

```bash
uv run celery -A app.ab_expert.tasks.celery_app:celery_app worker \
  --loglevel=INFO --queues=ingestion
```

然后登记文档并投递 Celery 任务：

```bash
uv run python -m scripts.enqueue_c3_demo
```

使用本地 C3 演示数据执行 C4 混合检索：

```bash
uv run python -m scripts.demo_c4_retrieve
```

该脚本使用确定性测试向量，只用于验证检索链路和 ACL。

使用本地确定性模型和 Fake DChat 执行 C5 Inbound 全流程：

```bash
uv run python -m scripts.demo_c5_inbound
```

C5 Webhook 入口：

```text
POST /api/v1/ab-expert/dchat/webhook
Header: x-webhook-token=<DCHAT_WEBHOOK_TOKEN>
```

Agent Worker 监听独立 `agent` 队列：

```bash
uv run celery \
  -A app.ab_expert.tasks.celery_app:celery_app \
  worker \
  --loglevel=INFO \
  --queues=agent
```

运行 C6 Golden Dataset 评估。默认使用确定性 Answer Generator：

```bash
uv run python -m scripts.run_c6_evaluation \
  --strategy all \
  --embedding-mode http \
  --reranker-mode http \
  --answer-mode deterministic
```

比较两次评估运行：

```bash
uv run python -m scripts.compare_c6_evaluations <baseline_run_id> <candidate_run_id>
```

Langfuse 默认关闭。设置以下变量后，Agent Worker 会记录 Graph、检索、
Reranker、LLM、引用校验和 DChat 发送链路：

```dotenv
LANGFUSE_ENABLED=true
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_HOST=https://cloud.langfuse.com
LANGFUSE_CAPTURE_CONTENT=false
```

Ragas LLM Judge 也只用于离线评估：

```dotenv
RAGAS_ENABLED=true
```

各部署角色按需安装可选依赖：

```bash
uv sync --extra rag --group dev
uv sync --extra ingestion --group dev
uv sync --extra inference --group dev
uv sync --extra evaluation --group dev
```

`inference` 依赖包含 Torch 和 FlagEmbedding，不建议与最小 API 镜像安装在同一环境。
