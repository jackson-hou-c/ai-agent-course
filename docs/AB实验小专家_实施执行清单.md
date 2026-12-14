# AB实验小专家：实施执行清单

> 当前分支：`feature/ab-master`
> 实施基线：`59c0afb`
> 输入文档：[企业级 RAG 实现文档](/Users/test/Desktop/python-aiagent/ai-agent-course/ai-agent-course/docs/AB实验小专家_企业级RAG实现文档.md)
> 使用方式：按阶段实施，每个阶段完成后先检查，再进入下一阶段

---

# 一、总体实施原则

整体采用“小型纵向切片 + 阶段验收门”的方式，避免先写完大量模块最后一次性联调。

每个阶段必须同时具备：

1. 可运行的代码；
2. 可执行的迁移或配置；
3. 自动化测试；
4. 手工检查命令；
5. 明确的退出条件；
6. 可回滚的提交边界。

所有新增 Python 文件必须在首部包含中文模块文档字符串，说明文件所属层、核心职责和边界；所有 Alembic 迁移必须在首部用中文说明修订目的。

建议的实施顺序：

```text
0. 开发环境、依赖和测试骨架
1. PostgreSQL 业务表与 Repository
2. 问答历史 + 值班最小纵切
3. 文档入库 + Celery + Embedding
4. Hybrid Retrieval + ACL
5. LangGraph + LangChain + DChat
6. Langfuse + Ragas
7. 压测、安全、部署和恢复演练
```

每次交付给检查时，统一提供：

```text
本阶段改动文件
新增或修改的数据表
新增 API
自动化测试结果
手工验证命令
当前已知限制
下一阶段计划
```

---

# 二、阶段总览

| 检查点 | 主要交付 | 完成标志 | 建议提交 |
| --- | --- | --- | --- |
| C0 | 工程依赖、配置、Compose、测试骨架 | 项目可安装、可启动、空测试通过 | `chore: bootstrap ab expert environment` |
| C1 | 全部 PostgreSQL 表、Alembic、Repository | 空库可迁移，约束和索引有效 | `feat: add ab expert database schema` |
| C2 | `qa_profile`、`qa_turn`、`duty_member`、内部 API | 写入历史、查询本人历史、设置/查询值班可运行 | `feat: add qa history and duty services` |
| C3 | Cooper Connector、Parser、Chunk、Celery、Embedding、双索引 | 一份文档能从 pending 到 completed | `feat: add knowledge ingestion pipeline` |
| C4 | BM25、pgvector、ACL、RRF、Reranker、Context | 两个不同权限用户同一 Query 得到不同合法结果 | `feat: add hybrid retrieval` |
| C5 | LangGraph、单 Agent、Answer、Citation、DChat | Webhook ACK 后异步回答并落 Query Log | `feat: add dchat rag workflow` |
| C6 | Langfuse、Ragas、评估集、回归报告 | 可复现比较两套 RAG 配置 | `feat: add rag evaluation and tracing` |
| C7 | 压测、安全、部署、恢复 | 验收标准全部通过 | `chore: harden ab expert deployment` |

`C0` 到 `C2` 不依赖大模型，应先完成。这样数据库、历史、值班、鉴权和测试框架等基础问题会在接入 RAG 之前暴露。

---

# 三、C0：开发环境与测试骨架

> 当前状态：已验收，进入 C1

## 目标

先建立可持续开发的工程环境，不实现业务功能。

## 工作内容

1. 按部署角色拆分依赖：

```text
api:
  FastAPI、LangChain、LangGraph、Langfuse、Redis、SQLAlchemy

ingestion-worker:
  Celery、Docling、Parser

inference:
  FlagEmbedding、Torch、Tokenizer

evaluation:
  Ragas、Datasets
```

2. 增加 `app/ab_expert`、`app/rag_inference`、`tests/unit`、`tests/integration`、`tests/eval`。

3. 扩展 Settings：

```text
DATABASE_URL
REDIS_URL
ELASTICSEARCH_URL
EMBEDDING_PROFILE
EMBEDDING_API_URL
RERANKER_API_URL
LANGFUSE_*
DCHAT_*
RAG_*
```

4. 增加 `.env.example`，不提交真实密钥。

5. 扩展 Docker Compose：

- PostgreSQL 使用带 pgvector 的镜像；
- Redis；
- Elasticsearch；
- 可选 RAG Inference；
- 可选 Langfuse。

6. 增加测试命令：

```bash
uv sync --group dev
uv run pytest -q
uv run ruff check app/ab_expert app/rag_inference tests/unit tests/integration
```

其他部署角色按需安装：

```bash
uv sync --extra rag --group dev
uv sync --extra ingestion --group dev
uv sync --extra inference --group dev
uv sync --extra evaluation --group dev
```

## 用户检查点

```bash
uv run pytest -q
docker compose up -d postgres redis
docker compose ps
curl http://127.0.0.1:8000/api/v1/health
```

预期：

- 空测试或基础测试通过；
- PostgreSQL、Redis 健康；
- FastAPI 健康接口可访问；
- 配置缺失时有明确启动错误，不使用危险默认值。

## 退出条件

- 不修改现有 Demo 的业务行为；
- 生产配置不会自动启 Hash Embedding、Memory Repository；
- 所有新增依赖能够锁定版本；
- 测试不依赖真实 GPU 或外部 LLM。

---

# 四、C1：数据库与 Repository

> 当前状态：已验收，进入 C2

## 目标

一次建立业务与 RAG 所需 PostgreSQL 结构，让后续功能只通过 Repository 访问数据库。

## 业务表

```text
webhook_event
inbound_ticket
qa_profile
qa_turn
duty_member
feedback
outbox_event
```

## 知识库表

```text
knowledge_documents
knowledge_document_acls
knowledge_chunks
knowledge_embeddings
knowledge_query_logs
knowledge_feedbacks
knowledge_ingestion_runs
```

## 评估表

```text
rag_eval_datasets
rag_eval_cases
rag_eval_runs
rag_eval_results
rag_eval_reports
```

## 关键约束

```text
webhook_event.message_key UNIQUE
inbound_ticket.message_key UNIQUE
qa_profile.dc_user_id UNIQUE
qa_turn.message_key UNIQUE
qa_turn.profile_id -> qa_profile.id
qa_turn.inbound_ticket_id -> inbound_ticket.id
knowledge_documents (tenant_id, source_type, source_id, source_version) UNIQUE
knowledge_document latest partial UNIQUE INDEX
knowledge_chunks (document_id, chunk_level, chunk_index) UNIQUE
knowledge_embeddings (chunk_id, embedding_profile) UNIQUE
```

## Repository

先实现接口和 SQLAlchemy 实现，不让 API 直接拼 SQL：

```text
WebhookEventRepository
InboundTicketRepository
QaHistoryRepository
DutyRepository
FeedbackRepository
OutboxRepository
DocumentRepository
ChunkRepository
EmbeddingRepository
KnowledgeQueryLogRepository
EvaluationRepository
```

## 自动化测试

- 数据库升级到 head；
- 重跑迁移无副作用；
- 唯一约束正确触发；
- 外键和级联策略正确；
- pgvector Extension 存在；
- ACL filter 可以命中/拒绝预期文档；
- Repository 能回滚失败事务。

## 用户检查点

```bash
uv run alembic upgrade head
uv run pytest tests/integration/db -q
docker compose exec postgres psql -U agent_user -d agent_db -c '\dt'
```

预期：

- 所有表存在；
- `qa_profile.dc_user_id`、`qa_turn.message_key`、`inbound_ticket.message_key` 有唯一约束；
- `knowledge_documents` 的 latest 版本唯一；
- `knowledge_embeddings.embedding` 为 pgvector 类型；
- 迁移可在空库执行。

## 退出条件

- 不使用 `Base.metadata.create_all()` 代替正式迁移；
- 不在表结构中保存业务权限的 JSON 副本；
- Repository 单元测试不依赖全局单例；
- 数据库失败能回滚，不留下半条业务记录。

---

# 五、C2：问答历史与值班最小纵切

> 当前状态：已验收，进入 C3

## 目标

在接入 RAG 之前，先验证 PostgreSQL、Outbox、FastAPI、权限和业务状态机能够正确协作。

## 本次实现的 API

```text
GET  /api/v1/ab-expert/duty/current
POST /api/v1/ab-expert/duty/set
GET  /api/v1/ab-expert/history
POST /api/v1/ab-expert/history/summary
```

## 写入链路

```text
发送最终回复成功
→ 在一个事务中写 outbox_event
→ RecorderWorker 消费
→ 创建或读取 qa_profile
→ 按 message_key 幂等插入 qa_turn
→ 更新 qa_seq 和 last_channel_id
```

## 查询链路

```text
服务端鉴权得到 dc_user_id
→ qa_profile
→ qa_turn ORDER BY created_at DESC
→ 时间范围、轮次和 Token 裁剪
→ HistorySummaryChain
```

## 值班链路

```text
设置值班：
校验权限
→ 校验 LDAP
→ 事务停用旧值班
→ 插入新值班
→ 清理 Redis 缓存

查询值班：
群值班
→ 不存在则全局值班
→ 都为空则返回 NOT_CONFIGURED
```

## 自动化测试

- 同一 `message_key` 只生成一条 `qa_turn`；
- `qa_seq` 与 `qa_turn` 数量一致；
- 用户 A 不能读取用户 B 的历史；
- 历史查询只访问 PostgreSQL；
- 设置群值班后旧记录失效；
- 群值班优先于全局值班；
- 值班事务失败时旧值班仍然有效；
- 重复设置值班不产生多条 active 记录。

## 用户手工检查

通过测试脚本或 API 示例依次完成：

```text
1. 写入一个测试用户的一轮问答
2. 查询该用户的 qa_profile
3. 查询该用户的 qa_turn
4. 调用 history API
5. 设置全局值班
6. 设置群值班
7. 查询当前值班
8. 验证其他用户无法读取该历史
```

## 退出条件

- 历史数据只从 PostgreSQL 产生和读取；
- 值班和转人工没有外部服务依赖；
- 所有写接口有鉴权；
- 事务、幂等和权限测试通过；
- 不启用 LLM 也能完成本阶段验收。

---

# 六、C3：文档入库链路

> 当前状态：已验收，进入 C4

## 实现顺序

```text
Source Connector Contract
→ Fake Cooper Connector
→ StorageService
→ Parser
→ Quality Gate
→ Parent-Child Chunker
→ Embedding Gateway
→ pgvector 写入
→ Elasticsearch Bulk 写入
→ 版本激活
```

## Celery 任务拆分

```text
sync_cooper_source
download_document
parse_document
chunk_document
embed_document
index_vector
index_bm25
activate_document_version
cleanup_old_version
```

每个任务必须记录：

```text
document_id
tenant_id
stage
attempt
task_id
started_at
finished_at
error_code
```

## 幂等规则

```text
任务 Key = document_id + content_hash + stage
数据库唯一键 = source_type + source_id + source_version
锁 = lock:index:{tenant_id}:{document_id}
```

## 双索引一致性

```text
新版本默认隐藏
→ Embedding 写入 pgvector
→ Chunk 写入 Elasticsearch
→ 校验两边数量
→ 事务切换 is_latest
→ 旧版本失效
```

任一步失败：

- 文档停留在明确失败阶段；
- 不激活新版本；
- 旧版本继续服务；
- 重试从失败阶段继续。

## 自动化测试

- Markdown、HTML、Docx、PDF 解析；
- 表格表头保留；
- Parent-Child 关系正确；
- 同一文档重复投递不重复生成 Chunk；
- 同一任务重复执行不重复写点；
- Embedding 维度不一致时失败；
- ES 写入失败时新版本不激活；
- 删除文档后不再被召回；
- Celery 超时、临时失败和重试状态正确。

## 模型测试分层

```text
单元测试：Fake Embedding，验证业务逻辑
集成测试：Fake 或小型固定模型，验证 PostgreSQL/ES
Smoke Test：真实 BGE-M3，验证加载、维度、批处理和延迟
```

## 用户检查点

使用一份 Markdown 和一份 PDF：

```text
1. 提交入库任务
2. 查看任务从 pending 到 completed
3. 查看 PostgreSQL 中 Document、Chunk、Embedding
4. 查看 Elasticsearch 中对应 Chunk
5. 更新文档并确认旧版本失效
6. 停用文档并确认双索引停止召回
```

## 退出条件

- 入库不阻塞 FastAPI；
- 同一文档可安全重试；
- 任一索引失败不污染在线版本；
- 文档状态可以从 PostgreSQL 还原；
- PostgreSQL、pgvector、Elasticsearch 三者数据可对账。

---

# 七、C4：混合检索

> 当前状态：已验收，进入 C5

## 实现顺序

```text
RequestContext
→ Query Understanding
→ Query Rewrite
→ ACL / status / version filter
→ Elasticsearch BM25
→ pgvector Dense Search
→ 合并去重
→ PostgreSQL 召回后复核
→ RRF
→ BGE Reranker
→ Parent Chunk
→ Context Builder
```

## ACL 校验

召回前：

- 将用户身份解析为 `allowed_principals`；
- ES filter 和 pgvector SQL 同时应用；
- 无权限文档不能占用 Top K。

召回后：

- 按 Chunk ID 回 PostgreSQL；
- 再次检查 tenant、status、latest、active、ACL；
- 失效候选从 Query Log 标记 `rejected_reason`。

## 自动化测试

- BM25 only；
- Vector only；
- Hybrid + RRF；
- Hybrid + RRF + Reranker；
- 无权限用户不能召回受控文档；
- 权限变化后旧 ES 候选会被后置复核丢弃；
- 旧版本文档不会进入 Context；
- 低分、空候选、冲突和无权限都能正确兜底；
- Reranker 超时后降级行为符合配置。

## 用户检查点

准备两个用户：

```text
用户 A：ab_platform 组
用户 B：普通角色，不在 ab_platform 组
```

使用同一个 Query：

```text
“美东任务为什么等待资源调度？”
```

检查：

- 两个用户的候选和来源不同；
- 用户 B 看不到用户 A 的受限文档；
- Query Log 中能看到两路候选和过滤原因；
- 最终回答只引用合法来源。

## 退出条件

- ACL 泄漏为 0；
- 两路检索可独立关闭和比较；
- RRF 权重不直接混合 BM25 与 Cosine 原始分数；
- 所有 Query Log 能还原候选和耗时。

---

# 八、C5：LangGraph、Agent 与 DChat

> 当前状态：已实现，等待用户验收

## 实现顺序

```text
Graph State
→ 规则路由
→ Duty / History 分支
→ 单个知识 Agent
→ search_ab_knowledge Tool
→ Evidence Grade
→ Answer Chain
→ Citation Validator
→ Webhook ACK
→ DChat Stream Reply
→ RecorderWorker
```

## Graph 路由

```text
SET_DUTY
TRANSFER
HISTORY
KNOWLEDGE_QA
```

只有 `KNOWLEDGE_QA` 进入知识 Agent。设置值班、转人工和历史查询不调用知识检索。

## Webhook ACK

ACK 是返回给 DC 自动化的 HTTP 受理确认，不是用户答案。

```json
{
  "status": "accepted",
  "run_id": "..."
}
```

ACK 前完成：

- 鉴权；
- 参数校验；
- `message_key` 幂等；
- 保存 `webhook_event` 和 `inbound_ticket`；
- 持久化待处理任务或 Outbox。

ACK 后异步执行 Agent、检索和模型调用。ACK 不能等待 LLM，也不能表示用户已收到回复。

## 自动化测试

- 四类路由各一组测试；
- 设置值班不调用 LLM；
- 转人工不调用 RAG；
- HISTORY 只读取 PostgreSQL；
- 证据不足不生成确定答案；
- 引用必须存在于本次 Context；
- DChat 重复投递不重复发送；
- ACK 重复消息返回同一个 `run_id`；
- Agent 失败不会回滚已返回的 ACK；
- DChat 发送失败按消息分段幂等重试。

## 用户检查点

```text
1. 用 Fake DChat 发送一轮普通知识问题
2. 检查 accepted + run_id
3. 检查 Graph 状态和最终回答
4. 检查 qa_turn 是否写入
5. 查询本人历史
6. 发送“设置值班”
7. 发送“转人工”
8. 发送“我之前问过什么”
```

预期：

- 所有消息从同一个 Webhook 入口进入；
- 用户只看到最终消息，不看到内部状态；
- 重复 Webhook 不产生第二条回答；
- 历史查询不进入 RAG；
- 未配置值班时明确返回未配置。

## 退出条件

- LangGraph 状态与 PostgreSQL 业务状态分离；
- Agent 不能直接修改租户、用户或 ACL；
- Webhook、Agent、DChat 三处失败可分别定位；
- Query Log、qa_turn 和 ticket 能通过 `message_key` 关联。

---

# 九、C6：Langfuse 与 Ragas

> 当前状态：已实现，等待用户验收

## Langfuse

接入目标：

```text
Webhook
→ Graph Node
→ Query Rewrite
→ Tool Call
→ BM25
→ Vector
→ RRF
→ Rerank
→ LLM
→ Citation Validation
→ DChat Send
```

记录：

- Trace ID；
- 每个阶段耗时；
- 模型、Prompt 版本、Token 和成本；
- 候选数量、重排分数和 fallback reason；
- 发送状态和业务码。

生产默认关闭原文捕获；敏感内容需要脱敏和采样。

## Ragas

准备 Golden Dataset：

```text
question
reference_answer
reference_sources
reference_chunks
required_keywords
should_abstain
should_transfer
metadata_filter
```

评估配置：

```text
BM25 only
Vector only
Hybrid + RRF
Hybrid + RRF + Reranker
不同 Prompt
不同 Chunk 配置
```

保存：

- 代码版本；
- Embedding Profile；
- Reranker Profile；
- LLM 和 Prompt 版本；
- 数据集版本；
- 全部指标、延迟和成本。

Ragas 指标是 LLM 辅助判断，ACL、引用和版本仍由确定性规则校验。

## 用户检查点

```text
1. 在 Langfuse 打开一条完整 Trace
2. 查看 Query Rewrite、两路召回、重排和最终回答
3. 找到对应 knowledge_query_logs
4. 运行同一评估集两次
5. 比较两套检索配置的指标
```

## 退出条件

- Langfuse 不可用不影响用户回答；
- 日志不泄漏 Token、ACL 和敏感正文；
- 评估结果可复现；
- 配置升级有回归报告和明确门禁。

## 当前实现

- Worker 根 Trace 使用业务 `trace_id` 的确定性 seed；
- LangGraph、Query Rewrite、BM25、pgvector、PostgreSQL 复核、RRF、
  Reranker、Parent Context、DChat 均有显式 Stage；
- LangChain CallbackHandler 记录 Agent 和 Answer LLM 调用；
- 默认 `LANGFUSE_CAPTURE_CONTENT=false`，只记录长度、计数、耗时和状态；
- Langfuse Client、Callback 或 flush 失败时自动降级，不影响问答；
- `knowledge_query_logs.langfuse_trace_id` 保存 Langfuse Trace ID；
- Golden Dataset 固定为 `ab_expert_golden:v1`，报告保存内容 SHA-256；
- 支持 BM25-only、Vector-only、Hybrid+RRF、Hybrid+RRF+Reranker；
- Ragas 0.4.4 负责 Faithfulness、Answer Relevance、Context Relevance 和
  Answer Correctness；
- ACL、引用、版本、fallback 和关键词覆盖由确定性规则检查；
- 运行、逐题结果、聚合指标、门禁和报告写入 PostgreSQL。

## 验证命令

```bash
uv run python -m scripts.run_c6_evaluation --strategy all

uv run python -m scripts.compare_c6_evaluations \
  <baseline_run_id> <candidate_run_id>
```

---

# 十、C7：生产加固

## 检查内容

- Webhook ACK P95/P99；
- 并发用户单飞；
- Celery 队列积压；
- Redis/ES 短暂不可用；
- Embedding/Reranker 模型服务超时；
- 大文档、长表格和扫描 PDF；
- 索引重建期间在线查询；
- DChat 出站限流；
- 数据保留和删除；
- 备份恢复和故障演练。

## 最终交付

```text
Docker Compose / 部署配置
Alembic 迁移
PostgreSQL + pgvector
Elasticsearch Mapping / Alias
Celery Worker
BGE-M3 / BGE Reranker Inference
FastAPI 业务 API
LangGraph / LangChain 工作流
Langfuse Trace
Ragas 评估报告
运维和故障恢复手册
```

---

# 十一、测试分层

```text
Unit
  纯业务算法、路由、RRF、ACL 构造、幂等规则

Repository
  真实 PostgreSQL，验证约束、事务和查询

Integration
  PostgreSQL + Redis + Elasticsearch + Fake 外部服务

Model Smoke
  BGE-M3 / Reranker 加载、维度、延迟和稳定性

Contract
  Cooper、DChat、Storage Adapter

End-to-End
  Webhook → Graph → Retrieval → Answer → DChat → Query Log

Evaluation
  Golden Dataset + Ragas + 自建硬指标
```

CI 必须能在没有 GPU、没有真实 LLM Key、没有真实 DChat 的情况下运行 Unit 和大部分 Integration 测试。

---

# 十二、实施检查方式

每个检查点完成后，审查顺序如下：

1. 先看 `git diff --stat` 和变更文件，确认范围没有扩散；
2. 运行本阶段自动化测试；
3. 按本阶段手工命令验证 API 或数据库；
4. 检查失败路径和权限边界；
5. 确认没有把临时 Fake、内存或调试配置带入生产默认值；
6. 通过后再进入下一检查点。

建议只提交已经通过本阶段验收的代码。真实 Cooper、DChat、LDAP、Elasticsearch 和 Langfuse 凭证不进入仓库。



