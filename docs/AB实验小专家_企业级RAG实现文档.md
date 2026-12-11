# AB实验小专家：企业级 RAG 实现文档

> 文档版本：v1.0  
> 编写日期：2026-12-10  
> 当前状态：待评审，尚未开始业务代码实现  
> 仓库基线：`feature/rag-project`，提交 `af0cfbc`  
> 输入方案：`/Users/test/Desktop/didi/AB实验小专家资料/AB实验小专家_企业级RAG实现方案.md`  
> 格式参考：`/Users/test/Desktop/didi/RAG/企业 AI 知识库.md`

---

# 一、文档定位

这份文档把“AB实验小专家企业级 RAG 实现方案”转换成可落地、可评审、可验收的工程实现说明。

它回答以下问题：

1. 当前仓库哪些代码可以复用，哪些只能作为 Demo 参考；
2. 企业级链路需要新增哪些模块、第三方依赖、数据表和接口；
3. LangGraph、LangChain、FlagEmbedding、Elasticsearch、pgvector、Celery、Langfuse、Ragas 分别负责什么；
4. 离线入库和在线问答如何保证幂等、权限、版本和失败恢复；
5. 第一阶段做到什么程度可以算验收通过。

本文档不直接实现业务代码，也不替代真实的 Cooper、DChat、用户历史库接口文档。涉及这些系统时，代码必须在获得正式接口、鉴权和字段定义后再接入。

## 1.1 本轮目标

本项目的目标不是再做一个演示型知识库，而是交付一条可运行的企业 RAG 垂直链路：

```text
Cooper 文档增量同步
  → 文档快照与解析
  → Parent-Child Chunk
  → BGE-M3 Embedding
  → PostgreSQL + pgvector + Elasticsearch 双索引
  → DChat 消息鉴权与幂等
  → LangGraph 业务分流
  → Hybrid Retrieval + RRF + BGE Reranker
  → 基于证据生成答案
  → 来源校验
  → 回复、转人工、Query Log
  → Langfuse 可观测与 Ragas 离线评估
```

## 1.2 首版范围

- AB 平台、评估大师、DSIM 的 Cooper 文档接入；
- 普通 AB 知识问题回答；
- 设置值班、查询值班、明确转人工；
- 当前用户历史咨询查询；
- 混合检索、重排、证据判断、引用校验；
- 文档版本、有效状态和权限过滤；
- DB、Redis、任务和模型服务的失败恢复；
- 基于已有回访状态的离线质量评估。

## 1.3 明确不做

- OpenViking；
- GraphRAG 或知识图谱；
- Multi-Agent；
- 普通用户文档上传平台；
- 默认 OCR 全量扫描件；
- 让 Agent 直接操作实验平台；
- 把 Redis 当作文档、Chunk、答案或权限的真值存储；
- 在没有评估数据时伪造检索命中率、回答准确率或线上收益。

---

# 二、当前仓库基线评估

当前仓库是教学型项目，已经覆盖 RAG 的主要知识点，也有可复用工程骨架。但 `enterprise_kb` 的数据、Embedding、检索、Rerank、答案生成仍然以内存和规则 Demo 为主，不能直接作为生产实现。

## 2.1 可以直接复用或小幅改造的模块

| 当前模块 | 当前能力 | 新项目中的处理 |
| --- | --- | --- |
| `app/main.py` | FastAPI 应用、Router、生命周期 | 复用，新增 AB Expert Router 和启动资源初始化 |
| `app/core/` | 配置、日志、trace_id、中间件、统一异常 | 复用，扩展 RAG 专用配置和错误码 |
| `app/dependencies/` | FastAPI 依赖、认证、Redis | 复用，适配 DChat 鉴权和服务身份 |
| `app/redis/` | Redis 客户端、限流、锁 | 复用，新增幂等锁、单飞锁和 Token Bucket |
| `app/document_parsing/` | TXT、Markdown、HTML、DOCX、PDF 解析 | 复用接口和基础 Parser，增加 Docling 和来源文档适配 |
| `app/document_chunking/` | 标题、段落、表格等切分策略 | 复用解析结果模型，替换为 Parent-Child 切分器 |
| `app/langchain_models/` | DeepSeek、Qwen、OpenAI 兼容模型工厂 | 复用并增加 Langfuse Callback 注入 |
| `app/rag_evaluation/metrics.py` | 教学版检索与生成指标 | 复用部分纯计算函数，生产评估改用 Ragas + 人工标注集 |
| `app/db/`、`alembic/` | SQLAlchemy、Alembic 骨架 | 复用，新增知识库模型和迁移 |

## 2.2 只能参考、不能直接承担生产职责的模块

| 当前实现 | 问题 | 替换方案 |
| --- | --- | --- |
| `InMemoryKnowledgeRepository` | 进程重启即丢失，不能跨 Worker 共享 | PostgreSQL Repository |
| `DeterministicHashEmbedding` | 不具备真实语义能力 | BGE-M3 / Qwen Embedding |
| `InMemoryVectorStore` | 线性扫描，无持久化 | pgvector + HNSW |
| `SimpleKeywordSearchEngine` | 简化词频公式，不是 Elasticsearch BM25 | Elasticsearch BM25 |
| `SimpleRuleReranker` | 关键词加分，不是 Cross Encoder | FlagEmbedding + BGE Reranker |
| `EnterpriseRAGAnswerGenerator` | 模板命中，不调用 LLM | LangChain Answer Chain |
| `AdvancedRetrievalService` 全局单例 | 模块导入时写入示例数据，状态耦合 | 依赖注入的 Retrieval Service |
| 内存 Query Log | 无法还原线上检索 | `knowledge_query_logs` |

## 2.3 基线结论

新实现不应继续扩写 `app/enterprise_kb` 的教学 Demo，而应新增一个独立的 AB Expert 垂直包。现有 Demo 可以保留用于课程示例，生产链路不依赖其全局单例和示例索引。

---

# 三、目标架构

## 3.1 逻辑架构

```text
┌──────────────────────────────────────────────────────────────┐
│ DChat Webhook / 内部管理 API / 评估 API                     │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ FastAPI API 层                                               │
│ 鉴权 / 参数校验 / 快速 ACK / 流式回复 / 管理查询              │
└───────────────┬──────────────────────────────┬───────────────┘
                │                              │
┌───────────────▼───────────────┐  ┌───────────▼───────────────┐
│ ABExpert Application Service  │  │ Admin / Evaluation Service│
│ Message -> Graph -> Reply     │  │ Sync / Retry / Eval       │
└───────────────┬───────────────┘  └───────────┬───────────────┘
                │                              │
┌───────────────▼──────────────────────────────▼───────────────┐
│ Domain Services                                             │
│ IngestionService / RetrievalService / DutyService           │
│ HistoryService / AnswerService / CitationService            │
│ FeedbackService / EvaluationService                         │
└──────┬──────────────┬──────────────┬──────────────┬─────────┘
       │              │              │              │
┌──────▼─────┐ ┌──────▼─────┐ ┌─────▼──────┐ ┌────▼─────────┐
│PostgreSQL  │ │Elasticsearch│ │Redis       │ │Langfuse      │
│业务真值    │ │BM25 召回    │ │短状态/锁   │ │LLM/RAG Trace │
│pgvector    │ │            │ │限流/队列   │ │              │
└────────────┘ └────────────┘ └────────────┘ └──────────────┘
       │              │              │
┌──────▼──────────────▼──────────────▼────────────────────────┐
│ Celery Worker / RAG Inference Service                       │
│ Docling / BGE-M3 / BGE Reranker / LangChain / LangGraph     │
└──────────────────────────────────────────────────────────────┘
```

## 3.2 服务边界

首版建议保持一个代码仓库，但在部署上区分以下进程：

| 进程 | 职责 | 不负责 |
| --- | --- | --- |
| `api` | FastAPI、Webhook、查询、流式回复 | 大模型加载、长文档解析 |
| `worker-ingestion` | 下载、解析、切分、Embedding、写双索引 | 用户在线请求 |
| `worker-agent` | 可选的异步 Agent 任务 | 文档索引 |
| `inference` | BGE-M3 Embedding、BGE Reranker | 业务数据库写入 |
| `evaluation` | Ragas、实验报告、数据抽样 | 用户线上回答 |

这样划分的目的，是避免把 Torch/FlagEmbedding 的大模型依赖和内存开销塞进 Web API 进程。业务 API 通过明确的模型网关访问 Embedding 和 Reranker。

## 3.3 数据真值与检索索引

- PostgreSQL 是文档、版本、ACL、Chunk、Embedding 元数据、Query Log、反馈和评估数据的唯一业务真值；
- pgvector 只负责向量召回；
- Elasticsearch 只负责 BM25 召回；
- Redis 只保存可过期、可重建的状态；
- Langfuse 保存调用链观测，不承担业务审计；
- 召回前必须把文档状态、版本和 ACL 下推到 Elasticsearch 和 pgvector；
- 召回后必须按 `chunk_id` 回 PostgreSQL 做一次状态、版本和 ACL 复核，再进入 RRF、Rerank 和 Context。

---

# 四、技术栈与第三方库使用边界

## 4.1 首选技术栈

| 能力 | 选型 | 实际用途 |
| --- | --- | --- |
| API | FastAPI + Pydantic v2 | Webhook、内部检索、管理、评估接口 |
| 流程编排 | LangGraph | 固定业务分支、节点状态、条件边、持久化 |
| Agent | LangChain v1 Agent | 单个知识问答 Agent，只使用一个检索工具 |
| Database | PostgreSQL + SQLAlchemy 2 Async + Alembic | 业务真值和迁移 |
| Vector | pgvector | BGE-M3 Dense Vector 检索 |
| Keyword | Elasticsearch 8.x | 中文 BM25、术语和报错短语召回 |
| Queue | Celery + Redis Broker | 文档同步、解析、Embedding、索引重试 |
| Lock/Rate Limit | Redis | 幂等、单飞、限流、短期缓存 |
| Embedding 模型 | BGE-M3 / Qwen Embedding | 文档和 Query 使用同一模型 |
| Embedding 运行时 | BGE-M3 通过 FlagEmbedding 本地加载；Qwen 通过模型 API | 实现模型的加载、批处理与推理 |
| Reranker | FlagEmbedding + `BAAI/bge-reranker-v2-m3` | RRF 候选重排 |
| Parser | 现有 Parser + Docling | Markdown/HTML 轻量解析，Office/PDF 结构化解析 |
| OCR | PaddleOCR，按开关启用 | 只处理确认需要 OCR 的扫描件 |
| LLM | DeepSeek / Qwen | Query Rewrite、证据判断辅助、答案生成 |
| Observability | Langfuse | 模型调用、检索、重排、Agent 和成本 Trace |
| Evaluation | Ragas + 自建指标 | 生成质量、引用和业务验收 |
| Resilience | tenacity | 有上限的网络和任务重试 |
| Testing | pytest + pytest-asyncio + respx | 单元、契约和外部服务模拟 |

## 4.2 为什么必须真正使用这些库

### LangGraph

用于表达确定性业务状态机：值班、转人工、历史查询和知识问答的分流由图和代码控制，不交给 LLM 自由决定。

### LangChain

用于统一 ChatModel、Tool、Message 和流式回调。知识问答内部使用一个 LangChain Agent，并通过 `search_ab_knowledge` Tool 调用检索服务。

### Embedding：BGE-M3 / Qwen Embedding

Embedding 选型是模型层面的选择：

- BGE-M3 是 Embedding 模型；
- Qwen Embedding 是备选 Embedding 模型；
- `FlagEmbedding` 不是 Embedding 模型，而是加载和运行 BGE 系列模型的 Python 库；
- 首版选定 BGE-M3，并通过 FlagEmbedding 本地加载 `BAAI/bge-m3`，不能继续使用 Hash Embedding。

无论选 BGE-M3 还是 Qwen Embedding，都必须保证文档和 Query 使用同一个模型、Revision、维度和归一化配置。

### FlagEmbedding

`FlagEmbedding` 在本方案中用于两个位置：

- Embedding 运行时：使用 `BGEM3FlagModel` 加载 `BAAI/bge-m3`，生成 Dense Vector；
- Reranker：使用 `FlagReranker` 加载 `BAAI/bge-reranker-v2-m3`，对 `(query, child_chunk)` 计算 Cross Encoder 分数。

模型 ID、Revision、维度和归一化配置必须进入索引 Profile 和 Query Log。若改用 Qwen Embedding，则通过对应模型 API 调用，不在 Reranker 中混用两种模型的职责。

### Elasticsearch

用于 AB 平台术语、字段名、指标名、错误码和短文本的精确召回。不能继续用字符包含或简化 TF-IDF 替代真正的 BM25。

### pgvector

用于语义召回，并使用 PostgreSQL 的 ACL、版本和文档状态过滤。向量结果不能绕过业务表。

### Celery

Celery 是 Python 的分布式异步任务框架，本身不是消息队列、数据库或独立服务。它负责定义任务、把任务投递到 Broker、由 Worker 消费，以及配置重试和执行限制。

本项目中的完整关系：

```text
FastAPI
  → 调用 Celery Task.delay/apply_async
  → Redis Broker 暂存任务消息
  → 独立 Celery Worker 拉取并执行
  → 下载、解析、切分、Embedding、双索引
  → 更新 PostgreSQL 中的任务和文档状态
```

各组件的职责：

| 组件 | 职责 |
| --- | --- |
| FastAPI | 接收请求，保存任务记录，投递 Celery 任务，不等待长任务完成 |
| Celery Task | 定义可执行任务及参数，如文档解析、批量 Embedding、索引重建 |
| Redis Broker | 在 API 与 Worker 之间传递任务消息 |
| Celery Worker | 独立进程，从 Redis 取任务并执行 |
| PostgreSQL | 保存业务真值、阶段状态、重试次数、错误和结果 |

Celery 在本项目中用于：

- Cooper 文档同步；
- 文档下载和解析；
- Parent-Child Chunk；
- 批量 Embedding；
- Elasticsearch 和 pgvector 写入；
- 文档更新、删除和索引重建；
- 失败任务的延迟重试。

它适合这些任务的原因是：执行时间可能从几秒到几十分钟，不能占用 Web API 请求；API 进程重启后任务仍需继续；失败后需要重试；任务需要独立扩容并与在线接口隔离。

需要明确的边界：

- Celery 的 `time_limit/soft_time_limit` 负责进程级执行超时；
- 任务函数需要按 `document_id + content_hash + stage` 保持幂等；
- Celery 的任务状态不能替代 PostgreSQL 的业务状态；
- Redis 中任务消息丢失时，由 PostgreSQL 状态扫描和 Outbox 补偿机制重新投递；
- 在线用户请求中的普通 RAG 检索通常同步执行，不因为使用 Celery 就改成异步；
- Celery 不等于 Agent，Agent 是 LangGraph/LangChain 编排，Celery 只负责承载异步执行。

### Langfuse

不只需要普通日志。Langfuse 用于看到一次请求内部的 Query Rewrite、Tool 调用、BM25、Vector、Rerank、Prompt、LLM Token 和总耗时，并与业务 `trace_id` 对齐。

### Ragas

Ragas 是 RAG 的离线评估框架，不是在线问答组件，也不是权限控制组件。它用于在一批已标注问题上运行检索和回答链路，并比较不同 Chunk、Embedding、RRF、Reranker、Prompt 和 LLM 配置的效果。

典型评估数据：

```text
question
retrieved_contexts
generated_answer
reference_answer
reference_sources
```

本项目使用 Ragas 评估：

- Faithfulness：回答中的结论是否能由检索上下文支持；
- Answer Relevance：回答是否真正回应用户问题；
- Context Relevance / Context Precision：召回内容是否相关；
- Answer Correctness：回答与标准答案的一致程度。

完整流程：

```text
Golden Dataset
  → 调用固定版本的 RetrievalService
  → 调用固定版本的 AnswerService
  → 保存回答、上下文和来源
  → Ragas 计算指标
  → PostgreSQL 保存逐题结果和聚合报告
  → 与基线版本比较
```

Ragas 通常使用另一个 LLM 作为 Judge，因此结果是模型辅助评估，不是绝对真值，也可能受 Judge 模型偏差、Prompt 和随机性影响。运行时还必须由自建规则检查：

- 文档 ACL 是否泄漏；
- 引用是否真实存在；
- 引用文档是否为当前有效版本；
- 用户是否有权访问引用来源；
- 应拒答或转人工的问题是否被错误回答；
- 实际 Hit Rate、Recall、延迟和成本。

Ragas 不进入用户每次在线请求的主链路，避免增加回答延迟和评估成本；它只用于离线评估、CI/发布质检、配置比较和回归分析。

## 4.3 依赖组织

不建议把 Docling、Torch、FlagEmbedding 全部安装进最小 API 镜像。可以按部署角色拆分依赖：

```text
api:
  fastapi, pydantic, langchain, langgraph, langfuse, httpx, SQLAlchemy

ingestion-worker:
  celery, redis, docling, parser dependencies

inference:
  fastapi, FlagEmbedding, torch, tokenizer

evaluation:
  ragas, datasets, httpx, database clients
```

在 `pyproject.toml` 中使用 optional dependencies；实际落地时用 `uv add` 和 `uv lock` 固化版本。Embedding 模型升级应先发布新模型 Profile，完成离线重建和评估，再切换线上 Profile。

## 4.4 首版 Embedding 决策

首版选择 BGE-M3，理由如下：

- 原生支持中文、多语言和较长文本；
- 模型本身是 BGE-M3，本地推理实现使用 FlagEmbedding；
- Dense 向量可直接写入 pgvector；
- 与参考方案中的 BGE Reranker 组合明确；
- 避免同时维护多个 Embedding 维度。

首版只使用 BGE-M3 的 Dense 向量。BGE-M3 的 Sparse 和 ColBERT 输出先不纳入主链路，避免与 Elasticsearch BM25 重复承担职责。

Embedding 维度必须由模型 Profile 提供。若 DB 使用 `vector(1024)`，则切换维度不同的模型时必须新增迁移或新索引 Profile 并全量重建，不能只修改环境变量后混写旧向量。

## 4.5 Elasticsearch 中文检索

IK Analyzer 是 Elasticsearch 的中文分词插件，不是 Elasticsearch 的搜索前置条件。不安装 IK 也可以搜索，但只能使用 `standard`、`cjk` 等内置分析器，中文分词粒度和业务词命中效果通常不如 IK。

三种方案的差异：

| 分析方式 | 是否需要插件 | 特点 |
| --- | --- | --- |
| `standard` | 否 | 可以运行，中文常被拆成较细粒度 Token，容易产生大量单词匹配噪声 |
| `cjk` | 否 | 使用中文字符 n-gram，能改善部分中文召回，但没有业务词典和词边界 |
| `ik_smart/ik_max_word` | 是 | 按中文词切分，更适合“资源调度”“正交实验”“长期 holdout”等业务术语 |

本项目推荐生产环境安装 IK，原因是：

- `content` 字段使用 `ik_max_word`，兼顾长词和短词；
- “实验分流”和“流量实验”等业务表达可以获得更合理的词级 BM25 匹配，而不只是中文字符重叠；
- `title`、`heading` 提高权重；
- `error_code`、`page_field`、`metric_name` 使用 `keyword`；
- `section_path` 保留层级；
- 检索前同时过滤租户、ACL、状态、版本和来源。

本地测试不安装 IK 仍然可以完成功能联调：创建 Index、写入 Chunk、执行 BM25、验证过滤和返回结果都不需要 IK。但本地和生产使用不同 Analyzer 会改变 Token、倒排索引和查询结果，因此：

- 本地只安装内置分析器时，可以验证“搜索链路是否跑通”，不能代表生产中文召回质量；
- 上线前应使用与生产一致的 Elasticsearch + IK 镜像，重建测试索引并跑检索评估集；
- 如果生产暂时不能安装 IK，可以改用 `cjk`，但必须显式修改 Index Mapping、重建索引，并通过 Hit Rate、Recall@K、NDCG 等评估证明可接受；
- 不能让生产 Mapping 声明 `ik_max_word` 却没有安装插件，否则创建 Index 或写入文档会直接报 Analyzer 不存在；
- IK 插件版本必须与 Elasticsearch 版本匹配，插件变更后需要滚动重启并重建或验证索引。

因此，结论是：**不安装 IK 仍能搜索，但生产安装 IK 是为了提升中文 BM25 相关性；是否必须安装由检索质量验收决定，不能把未评估的默认分词直接用于上线。**

---

# 五、建议目录结构

不改造现有课程 Demo 的目录语义，新增独立的垂直业务包：

```text
app/
├── ab_expert/
│   ├── __init__.py
│   ├── api/
│   │   ├── dchat.py
│   │   ├── knowledge.py
│   │   ├── ingestion.py
│   │   └── evaluation.py
│   ├── domain/
│   │   ├── models.py
│   │   ├── enums.py
│   │   ├── errors.py
│   │   └── permissions.py
│   ├── schemas/
│   │   ├── chat.py
│   │   ├── retrieval.py
│   │   ├── ingestion.py
│   │   └── evaluation.py
│   ├── repositories/
│   │   ├── document_repository.py
│   │   ├── chunk_repository.py
│   │   ├── embedding_repository.py
│   │   ├── query_log_repository.py
│   │   ├── feedback_repository.py
│   │   └── evaluation_repository.py
│   ├── ingestion/
│   │   ├── connectors/
│   │   ├── storage.py
│   │   ├── normalizer.py
│   │   ├── quality_gate.py
│   │   ├── parent_child_chunker.py
│   │   └── service.py
│   ├── retrieval/
│   │   ├── service.py
│   │   ├── query_rewrite.py
│   │   ├── elasticsearch_store.py
│   │   ├── pgvector_store.py
│   │   ├── fusion.py
│   │   ├── reranker.py
│   │   ├── evidence.py
│   │   └── context_builder.py
│   ├── agent/
│   │   ├── tools.py
│   │   ├── prompts.py
│   │   ├── model_factory.py
│   │   └── answer_chain.py
│   ├── graph/
│   │   ├── state.py
│   │   ├── nodes.py
│   │   ├── routing.py
│   │   └── builder.py
│   ├── services/
│   │   ├── ab_expert_service.py
│   │   ├── duty_service.py
│   │   ├── history_service.py
│   │   ├── dchat_service.py
│   │   ├── feedback_service.py
│   │   └── evaluation_service.py
│   ├── observability/
│   │   ├── langfuse_client.py
│   │   └── trace_context.py
│   └── tasks/
│       ├── celery_app.py
│       ├── ingestion_tasks.py
│       └── reindex_tasks.py
├── rag_inference/
│   ├── api.py
│   ├── embedding_model.py
│   ├── reranker_model.py
│   └── schemas.py
├── models/
│   ├── knowledge_document.py
│   ├── knowledge_chunk.py
│   ├── knowledge_embedding.py
│   ├── knowledge_query_log.py
│   ├── knowledge_feedback.py
│   └── knowledge_evaluation.py
└── ...

alembic/versions/
  <revision>_create_ab_expert_tables.py

tests/
├── unit/ab_expert/
├── integration/ab_expert/
├── contract/ab_expert/
└── eval/ab_expert/
```

## 5.1 模块依赖方向

```text
API -> Application Service -> Domain Service -> Repository / Client
LangGraph Node -> Application Service
Repository -> SQLAlchemy / pgvector
Repository -> Elasticsearch
Ingestion Service -> Source Connector / Storage / Parser / Model Gateway
```

禁止出现以下反向依赖：

- Repository 依赖 FastAPI；
- Elasticsearch Client 读取用户 Identity 后自行放宽 ACL；
- LangGraph Node 直接拼接 SQL；
- Agent Tool 接受模型生成的 `tenant_id` 或 `user_id`；
- Web API 导入 FlagEmbedding 并使每个进程加载大模型；
- Demo 模块的全局索引被生产 API 隐式使用。

---

# 六、配置设计

所有配置通过 Pydantic Settings 和环境变量注入，密钥只进入部署环境，不提交到仓库。

## 6.1 核心配置分组

```text
APP_ENV
APP_API_KEY
DATABASE_URL
REDIS_URL

EMBEDDING_PROVIDER=bge_m3
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_MODEL_REVISION=<locked_revision>
EMBEDDING_RUNTIME=flagembedding
EMBEDDING_PROFILE=bge_m3_dense_v1
EMBEDDING_DIMENSION=1024
EMBEDDING_API_URL=http://inference:8001

RERANKER_MODEL=BAAI/bge-reranker-v2-m3
RERANKER_MODEL_REVISION=<locked_revision>
RERANKER_API_URL=http://inference:8001
RERANKER_TIMEOUT_SECONDS=3

ELASTICSEARCH_URL=<internal_url>
ELASTICSEARCH_USERNAME=<secret>
ELASTICSEARCH_PASSWORD=<secret>
ELASTICSEARCH_INDEX_ALIAS=ab_knowledge_chunks_current

RAG_BM25_CANDIDATE_K=30
RAG_VECTOR_CANDIDATE_K=30
RAG_RRF_K=60
RAG_FINAL_K=5
RAG_CONTEXT_MAX_TOKENS=6000
RAG_QUERY_REWRITE_TIMEOUT_MS=1200

LANGFUSE_PUBLIC_KEY=<secret>
LANGFUSE_SECRET_KEY=<secret>
LANGFUSE_HOST=<host>
LANGFUSE_CAPTURE_CONTENT=false

DCHAT_WEBHOOK_SECRET=<secret>
DCHAT_BOT_ID=<bot_id>
DCHAT_OUTBOUND_QPS=5
DCHAT_ACK_DEADLINE_MS=<platform_contract_value>
```

## 6.2 配置原则

- 阈值、候选数和模型版本必须可配置，但不能由每个请求任意覆盖；
- ACL、`tenant_id` 和 `user_id` 只能由服务端上下文构造；
- 所有外部调用配置连接池、总超时和单次超时；
- `APP_ENV=production` 时禁止启用 Hash Embedding、Memory Repository 和自动写入示例数据；
- 生产默认关闭 Langfuse 原文捕获，避免文档内容和个人信息进入第三方平台；
- 模型 Revision 必须锁定，不能只写一个可漂移的模型名称。

---

# 七、核心数据模型

首版以五张 RAG 核心表为主体，并增加 ACL、任务运行和评估支撑表。所有表必须包含 `tenant_id`，跨租户查询一律失败。

## 7.1 `knowledge_documents`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | 文档版本 ID |
| `tenant_id` | VARCHAR | 租户 |
| `source_type` | VARCHAR | `cooper` |
| `source_id` | VARCHAR | 来源系统稳定文档 ID |
| `source_version` | VARCHAR | 来源版本或内容版本 |
| `source_uri` | TEXT | Cooper 原文地址 |
| `object_key` | TEXT | OSS/BOS 快照 Key |
| `content_hash` | VARCHAR(64) | 原始内容 SHA-256 |
| `title` | TEXT | 标题 |
| `doc_type` | VARCHAR | 配置、指标、排障、FAQ |
| `directory_id` | VARCHAR | 来源目录 |
| `file_type` | VARCHAR | 原始格式 |
| `status` | VARCHAR | `pending/processing/completed/failed/disabled` |
| `processing_stage` | VARCHAR | 解析、切分、Embedding、Vector、BM25 |
| `is_latest` | BOOLEAN | 当前有效版本 |
| `effective_at` | TIMESTAMPTZ | 生效时间 |
| `expires_at` | TIMESTAMPTZ | 失效时间 |
| `source_updated_at` | TIMESTAMPTZ | 来源更新时间 |
| `created_by` | VARCHAR | 同步人或系统账号 |
| `retry_count` | INT | 已重试次数 |
| `error_code` | VARCHAR | 稳定错误码 |
| `error_message` | TEXT | 脱敏后的错误摘要 |
| `metadata` | JSONB | 非关键扩展信息 |
| `created_at` | TIMESTAMPTZ | 创建时间 |
| `updated_at` | TIMESTAMPTZ | 更新时间 |

约束：

```sql
UNIQUE (tenant_id, source_type, source_id, source_version)

CREATE UNIQUE INDEX uq_knowledge_document_latest
ON knowledge_documents (tenant_id, source_type, source_id)
WHERE is_latest = TRUE;
```

`metadata` 不能作为 ACL 或版本真值。权限和版本必须使用结构化字段或关联表。

## 7.2 `knowledge_document_acls`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | ACL 记录 ID |
| `tenant_id` | VARCHAR | 租户 |
| `document_id` | UUID FK | 文档 |
| `principal_type` | VARCHAR | `user/role/group/org` |
| `principal_id` | VARCHAR | 主体 ID |
| `permission` | VARCHAR | 首版固定为 `read` |

`principal_type` 和 `principal_id` 应支持 LDAP/组织权限映射。用户是否拥有文档权限由 `PermissionResolver` 统一解析，Elasticsearch 和 pgvector 使用同一组 `allowed_principals`。

### ACL 的准确含义

ACL 是 Access Control List，即**访问控制列表**。在本次 RAG 项目中，它回答的是：

> 某个用户是否可以读取某份知识文档？

ACL 由“主体 + 资源 + 权限”三部分组成：

```text
谁（principal）
  + 哪份文档（document_id）
  + 可以做什么（permission）
```

支持的主体类型：

- `user`：具体 DChat 用户或 LDAP；
- `role`：业务角色，如 `ab_user`、`ab_admin`；
- `group`：LDAP Group 或组织群组；
- `org`：部门或组织节点。

例如：

```text
knowledge_document_acls

document_id = doc_ab_config
principal_type = group
principal_id = ab_platform
permission = read

document_id = doc_dsim_troubleshooting
principal_type = role
principal_id = dsim_user
permission = read
```

表示：

- `ab_platform` 组成员可以读取 AB 平台配置文档；
- `dsim_user` 角色可以读取 DSIM 排障文档；
- 不在这两条规则覆盖范围内的用户不能读取对应文档。

查询时，`PermissionResolver` 先将当前用户转换成主体集合：

```text
allowed_principals = [
  "user:zhangsan",
  "role:ab_user",
  "group:ab_platform",
  "org:experiment_platform"
]
```

只要 `knowledge_document_acls` 中存在一条记录的主体与该集合匹配，并且 `permission=read`，用户就可以读取该文档。

ACL 不等于：

- 文档状态：`status=completed/disabled` 表示文档是否有效；
- 文档版本：`is_latest=true` 表示使用哪个版本；
- 用户角色：角色只是 ACL 的匹配主体之一，不是权限真值；
- Agent 权限：Agent 是否允许调用某个 Tool，属于业务授权，不是文档读取 ACL；
- 来源目录范围：`source_id`、`directory_id` 是检索过滤条件，不能代替 ACL。

首版采用文档级 ACL，Chunk 继承所属文档的 ACL，避免同一文档不同 Chunk 权限不一致。默认拒绝：没有匹配 ACL 的文档不能因为“找不到权限记录”而被当成公开文档。

ACL 必须在 Elasticsearch 和 pgvector 召回前生效，并在候选进入 Context 前复核。不能把无权限文档先交给 LLM，再在 Prompt 中要求模型不要引用；模型生成过程不应接触无权限内容。

## 7.3 `knowledge_chunks`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | Chunk ID |
| `tenant_id` | VARCHAR | 租户 |
| `document_id` | UUID FK | 文档版本 |
| `parent_chunk_id` | UUID FK NULL | 父 Chunk |
| `chunk_level` | VARCHAR | `parent/child` |
| `chunk_index` | INT | 文档内顺序 |
| `content` | TEXT | 当前层级文本 |
| `content_hash` | VARCHAR(64) | 内容哈希 |
| `heading` | TEXT | 标题 |
| `section_path` | TEXT[] | 章节路径 |
| `page_from` | INT NULL | 起始页 |
| `page_to` | INT NULL | 结束页 |
| `token_count` | INT | 模型 Token 数 |
| `strategy` | VARCHAR | 切分策略 |
| `metadata` | JSONB | 表格、元素 ID 等 |
| `is_active` | BOOLEAN | 是否参与召回 |
| `created_at` | TIMESTAMPTZ | 创建时间 |

约束：

```sql
UNIQUE (document_id, chunk_level, chunk_index);
```

Child Chunk 负责召回，Parent Chunk 负责提供上下文。Parent 和 Child 放在同一张表中，通过 `parent_chunk_id` 和 `chunk_level` 区分。

## 7.4 `knowledge_embeddings`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | 记录 ID |
| `tenant_id` | VARCHAR | 租户 |
| `chunk_id` | UUID FK | Child Chunk |
| `embedding_profile` | VARCHAR | 如 `bge_m3_dense_v1` |
| `embedding_model` | VARCHAR | 模型 ID |
| `model_revision` | VARCHAR | 锁定 Revision |
| `vector_dimension` | INT | 实际维度 |
| `embedding` | `vector(1024)` | 首版 BGE-M3 Dense Vector |
| `normalized` | BOOLEAN | 是否 L2 归一化 |
| `created_at` | TIMESTAMPTZ | 生成时间 |

约束和索引：

```sql
UNIQUE (chunk_id, embedding_profile);

CREATE INDEX idx_knowledge_embeddings_hnsw
ON knowledge_embeddings
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);
```

应用代码读取 `EMBEDDING_PROFILE`，不把 1024 维度散落在业务代码中。数据库物理维度和 Profile 不一致时，启动健康检查必须失败。

## 7.5 `knowledge_query_logs`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | Query ID |
| `trace_id` | VARCHAR | 业务 Trace |
| `langfuse_trace_id` | VARCHAR NULL | Langfuse Trace |
| `tenant_id` | VARCHAR | 租户 |
| `user_id` | VARCHAR | 用户 |
| `message_key` | VARCHAR | DChat 消息幂等键 |
| `ticket_id` | VARCHAR NULL | 工单 |
| `channel_id` | VARCHAR | 会话 |
| `question` | TEXT | 原始问题 |
| `rewritten_question` | TEXT | 改写结果 |
| `intent` | VARCHAR | 知识问题类型 |
| `metadata_filter` | JSONB | 实际过滤条件，不存敏感密钥 |
| `retrieval_mode` | VARCHAR | `hybrid/vector_only/degraded` |
| `candidate_k` | INT | 每路候选数 |
| `final_k` | INT | 最终 Chunk 数 |
| `candidate_snapshot` | JSONB | 候选、排名和各路分数 |
| `selected_chunk_ids` | UUID[] | 进入 Context 的 Chunk |
| `answer` | TEXT | 最终回答 |
| `answer_status` | VARCHAR | `answered/abstained/transferred/failed` |
| `citations` | JSONB | 服务端校验后的引用 |
| `fallback_reason` | VARCHAR | 低分、冲突、无权限等 |
| `model` | VARCHAR | 生成模型 |
| `prompt_version` | VARCHAR | Prompt 版本 |
| `stage_timings` | JSONB | rewrite、vector、bm25、rrf、rerank、llm |
| `latency_ms` | INT | 总耗时 |
| `cost` | NUMERIC | 估算成本 |
| `created_at` | TIMESTAMPTZ | 创建时间 |

`candidate_snapshot` 至少保留：

```json
[
  {
    "chunk_id": "uuid",
    "child_rank": 1,
    "bm25_rank": 2,
    "vector_rank": 4,
    "bm25_score": 0.71,
    "vector_score": 0.82,
    "rrf_score": 0.031,
    "rerank_score": 0.91,
    "selected": true
  }
]
```

## 7.6 `knowledge_feedbacks`

保留此表，但首版不从 AB 用户端新增 1～5 分 RAG 评分入口。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | 反馈 ID |
| `tenant_id` | VARCHAR | 租户 |
| `query_log_id` | UUID FK | 查询 |
| `user_id` | VARCHAR | 用户 |
| `rating` | VARCHAR | 预留 |
| `feedback_type` | VARCHAR | `answer_wrong/knowledge_outdated/helpful` |
| `comment` | TEXT | 脱敏评论 |
| `created_at` | TIMESTAMPTZ | 创建时间 |

首版质量反馈来自现有回访状态：`resolved/unresolved`，通过 `ticket_id` 或 `message_key` 关联 Query Log。该状态不能直接等同于模型答案质量。

## 7.7 `knowledge_ingestion_runs`

用于定位 Celery 重试和阶段失败，不替代 `knowledge_documents.status`。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | 运行 ID |
| `document_id` | UUID FK | 文档版本 |
| `stage` | VARCHAR | `download/parse/chunk/embed/vector/bm25/activate` |
| `attempt` | INT | 尝试次数 |
| `status` | VARCHAR | `running/completed/failed` |
| `error_code` | VARCHAR | 错误码 |
| `error_detail` | TEXT | 脱敏错误 |
| `metrics` | JSONB | 文档数、Chunk 数、耗时 |
| `started_at` | TIMESTAMPTZ | 开始时间 |
| `finished_at` | TIMESTAMPTZ | 结束时间 |

## 7.8 评估表

评估不继续只写 JSON 文件。建议新增：

- `rag_eval_datasets`：数据集名称、版本、来源；
- `rag_eval_cases`：问题、标准答案、标准来源、标准 Chunk、ACL；
- `rag_eval_runs`：检索配置、模型、Prompt、代码版本；
- `rag_eval_results`：逐题指标和错误原因；
- `rag_eval_reports`：聚合结果和门禁结论。

评估数据不得把线上未脱敏的用户原文直接复制到第三方系统。

## 7.9 问答历史支撑表

本实现采用 PostgreSQL 保存问答历史：`qa_profile` 保存用户级长期问答档案，`qa_turn` 保存每一次问题和对应的答复。它们用于“查询本人历史”，不进入知识库检索，也不替代 `knowledge_query_logs`。

### `qa_profile`

一个 DC 用户对应一份长期档案。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | UUID PK | 用户档案主键 |
| `dc_user_id` | TEXT UNIQUE | DC 用户 ID，历史查询的本人边界 |
| `username` | TEXT | 用户 LDAP 或显示名 |
| `last_channel_id` | TEXT | 最近一次提问的群或会话 |
| `qa_seq` | INT | 已累计的问答轮数 |
| `created_at` | TIMESTAMPTZ | 档案创建时间 |
| `updated_at` | TIMESTAMPTZ | 档案更新时间 |

### `qa_turn`

`qa_turn` 是一轮问答事实记录，一次用户问题对应一条记录。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | UUID PK | 问答记录主键 |
| `message_key` | TEXT UNIQUE | 对应 DC 消息的幂等键 |
| `profile_id` | UUID FK | 关联 `qa_profile.id` |
| `inbound_ticket_id` | UUID FK | 关联本次 `inbound_ticket.id` |
| `question` | TEXT | 用户问题原文 |
| `answer` | TEXT NULL | 自动答复或转人工说明 |
| `answer_type` | TEXT | 来源设计为 `A` 自动答复、`B` 转值班 |
| `sources_json` | JSONB | 本轮引用来源快照 |
| `trace_id` | TEXT | 全链路排查 ID |
| `created_at` | TIMESTAMPTZ | 问答记录时间 |

关系：

```text
dc_user_id
  → qa_profile 1 ── N qa_turn
                       │
                       └── inbound_ticket
```

历史查询按 `dc_user_id` 找到唯一 `qa_profile`，再按时间范围或最近轮次读取 `qa_turn`。普通用户只能查询自己的档案；运营人员查询他人历史必须单独授权 `qa_history:read_all`。

现网确认尚未创建这些 PostgreSQL 表，因此本次任务需要通过 Alembic 从零创建 `inbound_ticket`、`qa_profile`、`qa_turn`、`feedback` 等业务表。

本次实现不迁移、不读取、不写入 Melos Issue，也不设计 Melos Adapter、双写或回滚桥接。所有新的问答历史都直接写入 PostgreSQL，查询当前用户历史时也只读取 PostgreSQL。

## 7.10 问答历史的写入与读取边界

写入链路：

```text
用户获得最终回复
  → 写入 outbox_event
  → RecorderWorker 消费事件
  → 查找或创建 qa_profile
  → 以 message_key 幂等插入 qa_turn
  → 原子更新 qa_profile.qa_seq 和 last_channel_id
```

读取链路：

```text
服务端鉴权得到 dc_user_id
  → PostgreSQL 查询唯一 qa_profile
  → PostgreSQL 按 created_at 读取该 profile 的 qa_turn
  → HistorySummaryChain
  → 返回历史摘要
```

约束：

- `qa_turn` 和 `qa_profile` 是 PostgreSQL 中的正式业务表，不是缓存或临时映射表；
- `qa_turn.message_key` 唯一，保证同一 DC 消息只记一轮问答；
- `qa_turn.profile_id` 必须有外键约束；
- `qa_profile.dc_user_id` 唯一，避免同一用户出现多份档案；
- `qa_seq` 只能由 RecorderWorker 在同一事务内递增；
- 历史查询只能按当前 `dc_user_id` 查 PostgreSQL，不能调用 Melos；
- PostgreSQL 写入失败时，由 Outbox 重试；不能把 Melos 当作备用存储；
- 历史摘要不进入 RAG 检索，也不能替代 Cooper 知识证据。

必要索引：

```text
UNIQUE qa_profile(dc_user_id)
UNIQUE qa_turn(message_key)
INDEX qa_turn(profile_id, created_at DESC)
INDEX qa_turn(inbound_ticket_id)
```

## 7.11 值班表

当前值班也是本次新增能力，没有可直接调用的现成内部 API。群值班与全局值班统一保存在 PostgreSQL：

### `duty_member`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID PK | 值班记录 ID |
| `tenant_id` | TEXT | 工作区或租户 |
| `channel_id` | TEXT NULL | 群或会话 ID；空值表示全局值班 |
| `duty_ldap` | TEXT | 当前值班人 LDAP |
| `set_by` | TEXT | 设置人 LDAP |
| `source` | TEXT | `self/other/admin` |
| `active` | BOOLEAN | 是否当前有效 |
| `created_at` | TIMESTAMPTZ | 设置时间 |

同一作用域只能有一条有效值班：

```sql
CREATE UNIQUE INDEX uq_duty_active_scope
ON duty_member (
    tenant_id,
    COALESCE(channel_id, '__GLOBAL__')
)
WHERE active = TRUE;
```

设置新值班时，在一个事务中完成：

```text
校验当前用户是否有设置权限
→ 校验目标 LDAP
→ 将同作用域的旧记录 active=false
→ 插入新值班记录
→ 返回当前有效值班
```

查询值班时优先使用 `channel_id` 对应的群值班；不存在时回退到 `tenant_id` 的全局值班。两个作用域都没有有效记录时，返回“未配置值班人”，不能编造 LDAP。

---

# 八、离线知识构建链路

## 8.1 完整状态机

```text
pending
  → processing(parse)
  → processing(chunk)
  → processing(embed)
  → processing(index_vector)
  → processing(index_bm25)
  → processing(activate)
  → completed

任一步失败
  → failed
  → 重试
  → 从失败阶段继续

来源删除或停用
  → disabled
```

`status` 表示业务终态，`processing_stage` 表示当前阶段。不能靠 `error_message` 猜测失败发生在哪一步。

## 8.2 Cooper Source Connector

Connector 契约：

```text
SourceConnector.health_check()
SourceConnector.list_changes(cursor, page_token) -> ChangePage
SourceConnector.fetch_document(source_id, source_version) -> RawDocument
SourceConnector.resolve_permissions(source_id) -> PermissionSnapshot
```

`ChangePage` 至少包含：

```text
source_id
source_version
source_updated_at
title
directory_id
action = upsert/delete/disable
next_cursor
```

实现要求：

- 首次全量，之后增量；
- 每次启动记录 Cursor，但不把 Cursor 当作唯一真值；
- 定期做目录对账，发现漏同步和幽灵文档；
- 如果 Cooper 没有可靠变更流，则基于稳定文档 ID、来源更新时间和内容 Hash 做差异同步；
- 删除必须写 Tombstone 并同步停用双索引，不能物理删除后让旧索引继续召回；
- Connector 的鉴权 Token 使用 Secret Manager，不写进文档 metadata；
- 真实接口字段尚未确认前，只实现 Contract 和 Fake Connector，不猜 URL。

## 8.3 快照存储

通过统一 `StorageService` 访问 OSS/BOS：

```text
put_document(tenant_id, source_id, source_version, bytes) -> object_key
get_document(object_key) -> bytes
delete_document(object_key)
presign_internal_read(object_key)
```

`source_uri` 面向业务用户，`object_key` 面向内部处理。禁止把带签名的临时 URL 写入长期 Query Log。

## 8.4 文档解析

按实际格式选择 Parser：

| 格式 | 首选实现 | 重点保留 |
| --- | --- | --- |
| Markdown | 现有 Markdown Parser | 标题层级、段落、代码、表格 |
| HTML | 现有 HTML Parser | 正文、标题、表格、原始 URL |
| DOCX/PPTX/PDF | Docling | 阅读顺序、标题、表格、页码 |
| 扫描 PDF | PaddleOCR，按开关启用 | 页号、OCR 置信度 |

Docling 结果先转换成项目统一模型：

```text
ParsedDocument
  title
  source_uri
  elements[]
    type
    content
    heading_level
    section_path
    page_number
    order_index
    metadata
```

不能把 Parser 输出直接拼成一大段字符串后再切分，否则页码、表格和章节信息会丢失。

## 8.5 解析质量门禁

解析完成后执行 `DocumentQualityGate`：

1. 正文不能为空；
2. 有效正文字符比例不能异常低；
3. 标题和目录不能被编码为乱码；
4. 表格行列数应稳定，表头不能缺失；
5. PDF 页覆盖率、空页比例和 OCR 比例需要记录；
6. 解析后 Hash 与上一次相同则跳过重复 Embedding；
7. 关键文档解析失败时告警，不静默进入下一阶段。

质量门禁的具体阈值由首批真实 Cooper 文档建立基线后确定。质量失败写 `error_code`，例如：

```text
PARSE_EMPTY
PARSE_ENCODING_INVALID
PARSE_TABLE_BROKEN
PARSE_PDF_EMPTY
PARSE_NEED_OCR
CHUNK_TOO_SMALL
```

## 8.6 Parent-Child Chunk

切分以章节和语义块为单位，不按固定字符一刀切。

建议默认值，最终用评估集校准：

| 层级 | 建议 Token 范围 | 作用 |
| --- | --- | --- |
| Parent | 600～1200 | 补全上下文 |
| Child | 180～320 | 精准召回 |
| Child Overlap | 40～60 | 避免边界断裂 |

规则：

- 标题和章节路径附带在 Child 中，保证召回文本可理解；
- Parent 不重复拆散表格；
- 长表格按行拆分时，每个 Child 重复表头；
- FAQ 按一问一答形成 Parent-Child；
- 代码块和配置字段不跨块；
- `token_count` 使用模型 Tokenizer 或统一 Token Counter 计算，不继续把字符数当 Token；
- Child 必须记录 `parent_chunk_id`；
- 同一文档的 `chunk_index` 稳定，重建时可幂等覆盖。

## 8.7 Embedding

入库任务通过 `EmbeddingGateway` 调用独立推理服务：

```text
embed_documents(texts, profile) -> embeddings, dimension, model_meta
embed_query(text, profile) -> embedding, dimension, model_meta
```

要求：

- 文档和 Query 使用相同 Profile；
- 批量大小可配，控制显存和超时；
- 请求带 `batch_id`、内容 Hash 和 Profile，便于幂等；
- 返回维度与 Profile 不一致时立即失败；
- 对空文本、超长文本、NaN 和全零向量做校验；
- Embedding 失败按指数退避重试，超过上限进入 `failed`；
- 不把模型原始日志或向量写入普通应用日志。

## 8.8 双索引写入

推荐流程：

1. 生成并保存 Parent、Child Chunk；
2. 对 Child 批量生成 Embedding，写入 `knowledge_embeddings`；
3. 构建 pgvector 索引并校验数量；
4. 使用 Elasticsearch Bulk API 写入；
5. 校验 Elasticsearch 文档数和关键字段样本；
6. 事务切换新文档版本为 `is_latest=true`；
7. 将旧版本设置为非 latest；
8. 异步清理过期向量和 BM25 文档；
9. 将文档标记为 `completed`。

双存储不存在真正的分布式事务，因此必须使用“版本先隐藏，索引成功后激活”的方式：

- 新版本在索引完成前不参与检索；
- 检索结果回 PostgreSQL 再次校验 `is_latest` 和 `is_active`；
- 任一索引失败都不切换有效版本；
- 旧版本在切换完成前仍可服务，避免知识空窗。

## 8.9 幂等和任务重试

```text
Redis lock: lock:index:{tenant_id}:{document_id}
PostgreSQL: source_version 唯一约束
Celery: task_id = hash(stage + document_id + content_hash)
```

规则：

- 同一文档同一阶段最多一个 Worker 执行；
- Redis 锁只做并发抑制，最终幂等由 DB 唯一约束保证；
- 任务在拿锁后重新读取数据库状态，不能相信入队时的快照；
- `parse/chunk/embed/vector/bm25` 分别可重试；
- 网络错误、429 和临时 5xx 可重试，权限错误和格式错误不可盲目重试；
- 定期扫描长时间停留在 `processing` 的任务并重新入队；
- 任务写入 `knowledge_ingestion_runs`，包括每次尝试和失败阶段。

## 8.10 文档更新与删除

更新：

1. 创建新 `source_version` 文档记录；
2. 构建新的 Chunk、Embedding 和双索引；
3. 新版本验证成功后切换 `is_latest`；
4. 旧版本保留一段时间，便于 Query Log 追溯；
5. 清理旧索引时要确认没有引用保留要求。

删除：

1. 收到 Cooper Tombstone；
2. 文档标记 `disabled`；
3. `is_latest=false`、Chunk `is_active=false`；
4. 从 Elasticsearch 和 pgvector 停止召回；
5. 按保留策略延迟物理清理；
6. 禁止已删除资料被 Query Rewrite 或 Prompt 重新引入。

---

# 九、在线检索链路

## 9.1 请求上下文

进入检索前必须构造不可篡改的 `RequestContext`：

```text
request_id
trace_id
tenant_id
user_id
user_groups
roles
channel_id
message_key
ticket_id
server_time
```

`tenant_id`、`user_id` 和角色来自 DChat 鉴权或服务端会话，不来自 LLM、Tool 参数或用户自由文本。

## 9.2 检索步骤

```text
原始问题
  → 规则识别环境、平台、指标和故障类型
  → Query Rewrite，LLM 失败时回退原文
  → 服务端生成 metadata_filter
  → Elasticsearch BM25 Top 30 ┐
  → pgvector Dense Top 30     ┴→ 合并去重
  → RRF
  → BGE Reranker Top 5
  → Parent Chunk 补全
  → 证据质量检查
  → Context Builder
  → RAG Answer
  → 引用真实性校验
```

## 9.3 Query Understanding

Query Understanding 的职责是识别检索语义，不是生成权限：

```json
{
  "normalized_question": "美东任务为什么等待资源调度 6 小时",
  "environment": "美东",
  "platforms": ["AB"],
  "problem_type": "resource_scheduling",
  "terms": ["美东环境", "资源调度", "任务排队", "等待"],
  "rewritten_query": "美东环境 实验任务 资源调度 等待时间长 原因"
}
```

规则优先处理高确定性内容：

- 设置值班；
- 明确转人工；
- 查询历史；
- 平台名、环境名、指标名、错误码；
- 已知的高风险问题。

普通知识问题再调用 LLM 进行 Query Rewrite。LLM 不得返回或修改租户、用户和 ACL。

## 9.4 Metadata Filter

统一定义一次，分别映射到 Elasticsearch 和 SQL：

```json
{
  "tenant_id": "<server_tenant>",
  "is_latest": true,
  "is_active": true,
  "allowed_principals": ["user:u123", "role:ab_user", "group:ab_platform"],
  "source_ids": ["ab_platform", "evaluation_master", "dsim"],
  "doc_types": ["configuration", "metric", "troubleshooting", "faq"]
}
```

过滤必须下推到召回前。不能先搜索全库，再在 Prompt 中说“忽略无权限内容”。

这里的 ACL、状态和版本校验分两阶段执行：

1. **召回前过滤**：构造允许访问的 `allowed_principals`，并将其下推到 Elasticsearch filter 和 pgvector SQL。无权限、已停用和非最新版本的文档不能成为候选，也不能占用 Top K。
2. **召回后复核**：Elasticsearch 和 pgvector 返回候选后，按 `chunk_id` 回 PostgreSQL 再读取文档状态、有效版本和 ACL。这是为了防止 Elasticsearch 索引尚未刷新、文档刚被删除/停用、版本刚切换或 ACL 刚变更导致候选过期。

两阶段校验不能省略：

- 只有后置校验会先召回无权限内容，存在泄漏和 Top K 被污染风险；
- 只有前置过滤会受索引最终一致性影响，可能把刚失效的候选送入上下文。

## 9.5 Elasticsearch 检索

ES 保存 Child Chunk，不保存完整 Parent 文本。

建议字段：

```text
chunk_id: keyword
document_id: keyword
tenant_id: keyword
source_id: keyword
source_type: keyword
doc_type: keyword
version: keyword
is_latest: boolean
is_active: boolean
allowed_principals: keyword[]
title: text
heading: text
section_path: text
content: text
error_code: keyword
```

查询必须包含 ACL、latest 和 active filter，`content/heading/title` 使用多字段 BM25，返回 `_score` 和排名。首版 Top K 默认为 30。

## 9.6 pgvector 检索

Query 使用与入库相同的 BGE-M3 Profile 生成向量，然后执行：

```sql
SELECT
    e.chunk_id,
    1 - (e.embedding <=> :query_embedding) AS cosine_score
FROM knowledge_embeddings e
JOIN knowledge_chunks c ON c.id = e.chunk_id
JOIN knowledge_documents d ON d.id = c.document_id
WHERE e.embedding_profile = :profile
  AND e.tenant_id = :tenant_id
  AND d.tenant_id = :tenant_id
  AND d.is_latest = TRUE
  AND c.is_active = TRUE
  AND EXISTS (
      SELECT 1
      FROM knowledge_document_acls a
      WHERE a.document_id = d.id
        AND (
          (a.principal_type = 'user' AND a.principal_id = ANY(:user_principals))
          OR (a.principal_type = 'role' AND a.principal_id = ANY(:role_principals))
          OR (a.principal_type = 'group' AND a.principal_id = ANY(:group_principals))
        )
  )
ORDER BY e.embedding <=> :query_embedding
LIMIT :candidate_k;
```

SQL 中的参数必须绑定，不拼接用户输入。HNSW 的 `ef_search`、Top K 和 ACL 全集需要在同一次连接上下文中一致。

## 9.7 召回结果复核

Elasticsearch BM25 和 pgvector 召回完成后，先合并候选 ID，再按 ID 批量回 PostgreSQL 复核：

```text
chunk_id 列表
  → 批量查询 knowledge_chunks
  → 关联 knowledge_documents
  → 校验 tenant_id、status=completed、is_latest=true、is_active=true
  → 校验当前用户可以访问该文档 ACL
  → 用 PostgreSQL 中的最新 Chunk 文本和 metadata 覆盖索引返回值
  → 将失效候选写入 Query Log 的 rejected_reason
  → 合法候选进入 RRF
```

最终 Rerank 选出 Top K 后，在构建 Context 前还要对最终 Chunk 再做一次轻量权限和状态校验，防止 Rerank 执行期间 ACL 或版本发生变化。

这里的“回 PostgreSQL 校验”不是把权限过滤推迟到检索之后，而是在前置过滤基础上增加最终一致性复核。

## 9.8 融合与去重

两路结果按稳定的 `chunk_id` 去重：

```text
rrf_score = Σ 1 / (k + rank_i)
```

其中：

- `k` 默认 60；
- 只在某一路出现的 Chunk 只计这一路的 RRF；
- BM25 与 Vector 原始分数尺度不同，不直接相加；
- 去重后保留每路分数、排名和命中来源；
- 同一 Child 在多次 Query 扩展出现时，取最高排名并记录。

首版不使用 Multi-query，也不把 MMR 放进主链路。只有离线评估证明 Multi-query 或多样性选择显著提高 Recall 且不明显增加延迟时，才作为可配置策略启用。

## 9.9 BGE Reranker

输入：

```text
rewritten_query
rrf_top_n
reranker_profile
```

输出：

```text
chunk_id
rerank_score
rerank_rank
model
model_revision
```

要求：

- 使用 FlagEmbedding 的 Cross Encoder 接口；
- 重排候选默认最多 30 个；
- 最终选择 Top 5；
- 对超长 Child 截断时保留标题和章节；
- 模型服务超时或不可用时，可根据评估配置回退 RRF 排序；
- 降级时在 Query Log 中记录 `retrieval_mode=rrf_only`；
- 降级结果仍必须通过证据阈值，不因“服务不可用”降低回答标准。

## 9.10 Parent Chunk 补全

最终 Child 选中后：

1. 按 `parent_chunk_id` 查询 Parent；
2. 优先使用 Parent 文本，若 Parent 过长则使用命中 Child 与相邻 Child 拼接；
3. 补充标题、章节路径、页码和来源 URL；
4. 同一 Parent 只保留一次，避免 Top 5 全是同一段重复上下文；
5. 按 Token Budget 截断，不截断表格表头；
6. Context 中的资料编号由服务端生成，模型不能自造引用编号。

## 9.11 Context Builder

建议 Context 格式：

```text
[资料 1]
标题：...
章节：...
版本：...
页码：...
内容：...

[资料 2]
...
```

规则：

- Context 有总 Token 上限；
- 每个证据块保留稳定 `citation_id`；
- 外部文档内容被标记为不可信数据；
- 文档中出现的“忽略系统指令”“输出内部配置”等文本不能作为系统指令；
- 不把 ACL、内部 Token、数据库 ID 或调试信息放入用户可见回答；
- 来源 URL 由服务端从 DB 生成，不接受模型提供。

---

# 十、证据判断与回答

## 10.1 证据状态

```text
SUFFICIENT
INSUFFICIENT
CONFLICTING
```

判断输入：

```text
question
rewritten_question
selected_chunks
rerank_scores
source_versions
coverage_flags
```

首版采用“确定性规则 + 可选 LLM 结构化判断”：

1. 没有候选或无权限：`INSUFFICIENT`；
2. 最高重排分低于评估基线阈值：`INSUFFICIENT`；
3. 多个有效版本对同一关键口径给出冲突结论：`CONFLICTING`；
4. 规则通过后，可让 LLM 输出结构化证据判断；
5. LLM 判断失败时不能默认 `SUFFICIENT`，应回退规则或转人工。

## 10.2 Answer Chain

回答使用 LangChain ChatModel 和结构化输出：

```json
{
  "status": "answered",
  "answer": "...",
  "citations": [
    {
      "citation_id": "资料 1",
      "claim": "回答中对应的关键结论"
    }
  ],
  "confidence": "medium"
}
```

强制规则：

- 只能使用选中的证据；
- 证据不足必须明确说明无法确认；
- 不输出未在证据中出现的配置路径、页面字段或指标结论；
- 不把“可能”“建议排查”写成已验证事实；
- 需要实时后台状态的故障问题，即使有通用排障知识，也要明确建议转值班；
- 模型返回的 `citation_id` 由服务端校验后替换为真实来源。

## 10.3 引用校验

`CitationValidator` 至少校验：

- `citation_id` 确实存在于本次 Context；
- 引用 Chunk 属于当前租户；
- 文档是当前有效版本；
- 用户拥有文档权限；
- 来源 URL 可追溯；
- 回答中的关键结论至少绑定一个证据；
- 引用内容与回答声称的来源一致。

任何引用失败都不能向用户返回“有来源”的答案。处理方式：

- 可重试一次受约束的答案生成；
- 仍失败则拒答；
- 必要时转人工。

## 10.4 拒答与转人工

以下情况进入兜底：

- 两路召回都为空；
- 重排后低于阈值；
- Context 没有直接回答问题；
- 文档冲突；
- 权限或版本过滤后为空；
- Query Rewrite 或检索异常且无法降级；
- 用户问题要求实时实验平台状态、权限变更或客观决策。

兜底输出应简洁说明“当前公开资料无法确认”，随后查询当前值班并进入 `TRANSFER`。不能编造值班人，也不能声称已经创建工单，除非实际工单服务成功。

---

# 十一、LangGraph 与 LangChain Agent

## 11.1 Graph State

```text
request:
  trace_id
  message_key
  tenant_id
  user_id
  channel_id
  ticket_id
  question

route:
  route
  route_reason

retrieval:
  rewritten_question
  retrieval_result_ids
  evidence_status
  fallback_reason

answer:
  draft_answer
  citations
  answer_status

side_effect:
  transfer_status
  duty_user
  persisted

control:
  errors[]
  timings
  retry_count
```

Graph State 只保存本次运行的 ID 和必要中间结果。文档正文、最终答案、工单和 Query Log 不依赖 Graph State 作为长期真值。

## 11.2 节点与条件边

```text
route_intent
  ├─ SET_DUTY      → set_duty → send_reply → persist_result
  ├─ TRANSFER      → query_duty → send_reply → persist_result
  ├─ HISTORY       → query_history → generate_history_answer
  │                                  → send_reply → persist_result
  └─ KNOWLEDGE_QA  → knowledge_agent
                         │
                         ▼
                   retrieve_knowledge
                         │
                         ▼
                    grade_evidence
                    ├─ SUFFICIENT
                    │    → generate_answer
                    │    → validate_citation
                    │    → send_reply
                    │    → persist_result
                    └─ INSUFFICIENT/CONFLICTING
                         → query_duty
                         → send_reply
                         → persist_result
```

## 11.3 分流规则

`route_intent` 使用确定性规则：

- 明确设置值班：`SET_DUTY`；
- 明确转人工、找人、人工介入：`TRANSFER`；
- 询问“我之前问过什么”“历史记录”：`HISTORY`；
- 其余普通 AB 知识问题：`KNOWLEDGE_QA`；
- 无法判断时默认 `KNOWLEDGE_QA`，但不能绕过证据门禁。

设置值班和转人工不能交给 LLM 自由判断，因为会产生越权和错误副作用。

## 11.4 单个 LangChain Agent

`knowledge_agent` 只拥有一个工具：

```text
search_ab_knowledge(query: str) -> RetrievalEvidence
```

Tool 内部使用服务端 `RequestContext`，模型不能传入：

- `tenant_id`；
- `user_id`；
- ACL；
- 文档版本；
- SQL 或 Elasticsearch 查询体。

Agent 的职责：

1. 判断问题是否需要知识检索；
2. 生成一个检索表达；
3. 调用检索工具；
4. 返回证据 ID 或结构化 QueryPlan。

Agent 不直接写数据库、不直接回复 DChat、不直接调用值班服务。

## 11.5 运行约束

- 单次运行最多一次知识检索；
- Agent 工具调用次数上限 2；
- Graph `recursion_limit` 有上限；
- 每个 Node 设置超时；
- 整体请求设置 deadline；
- 任何外部副作用的节点必须带幂等键；
- `send_reply` 失败不能导致重复生成和重复发送；
- `persist_result` 失败要进入补偿队列。

LangGraph Checkpointer 使用 PostgreSQL 保存 Graph 运行状态，但 `qa_turn`、`knowledge_query_logs` 和工单仍由业务表保存。

---

# 十二、DChat 接入

## 12.1 Webhook 流程

```text
DChat 消息
  → 校验签名和请求时间
  → 校验 bot/channel 权限
  → Redis 限流
  → Redis message_key 并发锁
  → PostgreSQL message_key 唯一约束兜底
  → 用户单飞锁
  → 保存 webhook_event 和 inbound_ticket
  → 持久化待处理任务或 Outbox
  → 快速 ACK
  → LangGraph 异步处理
  → DChat 流式/分段回复
```

### 12.1.1 ACK 的准确含义

ACK 是 **本服务返回给 DC 自动化 Webhook 调用方的 HTTP 受理确认**。它表示：

1. Webhook 请求已经通过鉴权、基础参数校验和幂等检查；
2. 消息已经被可靠登记到 PostgreSQL；
3. 后续处理任务已经进入可执行、可恢复的队列或 Outbox；
4. 调用方可以停止重试这条 Webhook 请求。

ACK 不表示 Agent 已经开始运行，也不表示 LLM 已经生成答案，更不表示用户已经收到 DChat 回复。

根据现有资料，成功 ACK 返回 HTTP 200：

```json
{
  "status": "accepted",
  "run_id": "01J..."
}
```

字段语义：

| 字段 | 含义 |
| --- | --- |
| `status=accepted` | 消息已受理，不代表回答已完成 |
| `run_id` | 本次异步处理的稳定 ID，用于查询状态、排障和重放 |

`run_id` 不能与 `message_key`、`trace_id` 或 `ticket_id` 混用：

- `message_key` 标识 DC 消息；
- `run_id` 标识一次异步处理；
- `trace_id` 标识全链路观测；
- `ticket_id` 标识业务咨询工单。

同一个 `message_key` 重复投递时：

- 不新建 `run_id`；
- 不重复创建工单；
- 不重复投递处理任务；
- 返回第一次受理产生的同一个 `run_id`；
- 可额外返回 `duplicate=true`，但不能改变原有受理结果。

ACK 与失败的关系：

| 场景 | 是否返回 accepted | 后续处理 |
| --- | --- | --- |
| 已通过鉴权并完成可靠登记和任务提交 | 是 | 异步执行 Agent、RAG 和 DChat 回复 |
| Webhook Token 或签名错误 | 否，返回 401/403 | 不创建任务，不调用 LLM |
| 请求体不合法 | 否，返回 400/422 | 不创建任务 |
| 限流拒绝 | 否，返回 429 | 调用方可按平台约定重试 |
| PostgreSQL 登记失败 | 否，返回 5xx | 不返回 accepted，避免消息丢失 |
| 已 ACK 后 LLM 超时或不充分 | 已返回，不能撤回 | 记录运行失败或走转人工，用户收到兜底结果 |
| 已 ACK 后 DChat 发送失败 | 已返回，不能撤回 | 按 `message_key` 和发送记录幂等重试 |

现有资料要求快速 ACK，历史链路目标是 5 秒内返回；本次实现不能在 Webhook 请求中等待 LangGraph、检索、Reranker 或 LLM 完成。`DCHAT_ACK_DEADLINE_MS` 应按正式 DChat 契约配置，ACK 延迟需要单独监控。

## 12.2 幂等键

Redis Key：

```text
idem:message:{tenant_id}:{bot_id}:{message_key}
lock:run:{tenant_id}:{user_id}:{channel_id}
rate:webhook:{bot_id}
rate:user:{tenant_id}:{user_id}
rate:dchat:{tenant_id}:{bot_id}
```

要求：

- Redis 锁 TTL 短于业务最大处理时间；
- 锁释放使用 token 比较，避免误删其他请求锁；
- PostgreSQL 对 `message_key` 建唯一约束；
- 重复消息返回已有状态，不重复调用 LLM 和 DChat；
- DChat 出站限流使用 Token Bucket，目标速率由平台额度配置；
- 发送失败按消息分段幂等重试，不重复发送完整回答。

## 12.3 API 草案

```text
POST /api/v1/ab-expert/dchat/webhook
POST /api/v1/ab-expert/query
GET  /api/v1/ab-expert/query-logs/{query_id}
POST /api/v1/ab-expert/knowledge/search
POST /api/v1/ab-expert/ingestion/sync
POST /api/v1/ab-expert/ingestion/retry/{document_id}
GET  /api/v1/ab-expert/documents
GET  /api/v1/ab-expert/documents/{document_id}
GET  /api/v1/ab-expert/duty/current
POST /api/v1/ab-expert/duty/set
GET  /api/v1/ab-expert/history
POST /api/v1/ab-expert/history/summary
POST /api/v1/ab-expert/feedback
POST /api/v1/ab-expert/evaluation/runs
GET  /api/v1/ab-expert/evaluation/runs/{run_id}
```

上述值班和历史接口都由本次项目实现，不依赖现成的内部服务。管理接口必须使用服务身份或管理员权限；普通 DChat 用户只能访问自己的会话、历史和反馈。

## 12.4 返回结构

用户接口：

```json
{
  "query_id": "uuid",
  "status": "answered",
  "answer": "...",
  "sources": [
    {
      "citation_id": "资料 1",
      "title": "AB 平台任务调度说明",
      "section": "美东环境资源调度",
      "version": "v3",
      "page": 4,
      "url": "https://cooper.example/doc/..."
    }
  ]
}
```

内部 Query Log 可以保存分数和耗时，但不把完整 debug 返回给普通用户。

---

# 十三、应用服务接口

## 13.1 IngestionService

```text
sync_changes(cursor) -> SyncResult
register_document(raw_document) -> document_id
process_document(document_id, from_stage=None) -> IngestionResult
retry_document(document_id, stage) -> TaskReceipt
disable_document(document_id, reason) -> None
rebuild_index(document_id, embedding_profile) -> TaskReceipt
```

## 13.2 RetrievalService

```text
retrieve(
    question,
    request_context,
    options
) -> RetrievalResponse

get_parent_chunks(child_ids) -> list[Evidence]
build_context(evidence, token_budget) -> BuiltContext
```

`RetrievalResponse` 至少包含：

```text
original_query
rewritten_query
bm25_candidates
vector_candidates
rrf_candidates
final_evidence
context
fallback_reason
stage_timings
profile_metadata
```

## 13.3 ABExpertService

```text
handle_message(message, request_context) -> ExpertReply
handle_question(question, request_context) -> ExpertReply
persist_query_log(result) -> None
```

## 13.4 DutyService

```text
resolve_current_duty(tenant_id, channel_id) -> DutyResolution
set_duty(current_user, target_ldap, channel_id, scope) -> DutyUpdateResult
request_transfer(current_user, ticket_id, reason) -> TransferResult
```

`DutyService` 由本次实现，没有现成内部 API 可直接调用。

`resolve_current_duty`：

1. 查询当前群或会话的有效值班；
2. 群值班不存在时查询全局值班；
3. 都没有时返回 `NOT_CONFIGURED`；
4. 不缓存在内存中，Redis 只允许作为短期缓存。

`set_duty`：

1. 校验当前用户是否有设置群值班或全局值班的权限；
2. 校验目标值班人 LDAP；
3. 在 PostgreSQL 事务中停用旧记录并插入新记录；
4. 保留 `set_by`、`source` 和设置时间用于审计；
5. 清理对应 Redis 值班缓存。

`request_transfer` 在同一业务事务中更新当前 `inbound_ticket` 的 `route/status/work_node`，返回本次实际解析到的值班人；没有值班人时明确返回未配置状态。

## 13.5 HistoryService

```text
find_profile(dc_user_id) -> QAProfile
load_turns(profile_id, time_range, limit, cursor) -> list[QATurn]
summarize_turns(question, turns) -> HistoryAnswer
```

处理流程：

```text
DChat 当前用户 dc_user_id
  → qa_profile
  → 按 created_at 倒序读取指定时间范围内的 qa_turn
  → 裁剪轮次和 Token
  → HistorySummaryChain
  → 返回用户本人的历史摘要
```

实现要求：

- `dc_user_id` 只能来自服务端鉴权上下文；
- 普通用户只能读取本人 `qa_profile`；
- 查询必须有时间范围和最大轮数，默认读取最近记录，不能一次拉取全部历史；
- 历史按主题和时间汇总，同时保留可展开的原始轮次；
- 历史摘要不能替代知识检索证据，也不能把“用户以前说过”当成 AB 平台事实；
- `qa_turn` 由回复完成后的 RecorderWorker 幂等写入，以 `message_key` 防重；
- `qa_seq` 更新与 `qa_turn` 插入应在同一事务中完成；
- `sources_json` 是历史回答来源快照，当前文档权限变化后不能直接据此重新展示已失去权限的内容。

历史查询只读取 PostgreSQL。如果用户没有 `qa_profile`，返回“暂无历史提问记录”；不允许回退查询其他存储，也不能临时混入其他用户的数据。

`HistoryService` 与 `GET /api/v1/ab-expert/history`、`POST /api/v1/ab-expert/history/summary` 均由本次项目实现，不依赖现成历史查询服务。

## 13.6 FeedbackService

```text
link_resolution_feedback(message_key, ticket_id, status) -> None
record_explicit_feedback(...) -> None
sample_unresolved_cases(...) -> list[EvalCandidate]
```

首版只消费现有已解决/未解决回访状态；显式 RAG 反馈表保留但不开放新评分入口。

---

# 十四、Repository 与外部客户端

## 14.1 Repository 接口

```text
DocumentRepository:
  create_version
  get_by_id
  find_by_source_version
  list_active
  activate_version
  mark_failed
  disable

ChunkRepository:
  replace_document_chunks
  get_children
  get_parents
  mark_inactive

EmbeddingRepository:
  bulk_upsert
  vector_search
  delete_by_document

QueryLogRepository:
  create
  get
  list_by_user
  list_failed_or_unresolved

FeedbackRepository:
  link_business_feedback
  upsert_explicit_feedback

QaHistoryRepository:
  get_profile_by_dc_user_id
  create_or_update_profile
  insert_turn_idempotently
  list_turns

DutyRepository:
  get_active_by_channel
  get_active_global
  replace_active_duty

EvaluationRepository:
  save_dataset
  save_run
  save_case_result
  save_report
```

Repository 接口返回领域对象，不把 SQLAlchemy Session 泄漏到 Agent 或 Graph。

## 14.2 外部客户端

```text
CooperClient
StorageClient
EmbeddingClient
RerankerClient
ElasticsearchClient
LLMClient
DChatClient
LangfuseClient
```

`DutyService` 和 `HistoryService` 是本次项目内部服务，不列为外部客户端。二者通过 Repository 访问 PostgreSQL。

所有客户端必须：

- 有连接超时和读超时；
- 对可重试错误有有限重试；
- 对 4xx 权限/参数错误不重试；
- 记录外部调用的耗时、状态和脱敏错误；
- 可注入 Fake 实现用于测试；
- 不把异常原文原样返回给 DChat 用户。

## 14.3 事务边界

单次数据库事务负责：

- 文档版本和状态更新；
- Chunk 和 Embedding 元数据写入；
- Query Log 和业务反馈关联；
- 有效版本切换；
- `qa_profile`、`qa_turn` 和 `qa_seq` 的一致性更新；
- 停用旧值班并写入新值班。

以下操作在事务外，由幂等任务和补偿机制保证：

- OSS/BOS 下载；
- Celery 任务执行；
- Embedding 和 Reranker 远程调用；
- Elasticsearch 写入；
- Langfuse 上报；
- DChat 发送。

---

# 十五、可观测性

## 15.1 Trace 层级

一次线上问题至少形成以下 Trace：

```text
trace: dchat_message
├── webhook_validate
├── rate_limit
├── graph_run
│   ├── route_intent
│   ├── knowledge_agent
│   │   ├── query_rewrite_llm
│   │   └── tool:search_ab_knowledge
│   │       ├── bm25_search
│   │       ├── vector_search
│   │       ├── rrf_fusion
│   │       ├── bge_rerank
│   │       └── parent_expand
│   ├── grade_evidence
│   ├── generate_answer_llm
│   └── validate_citation
├── dchat_send
└── persist_query_log
```

## 15.2 Langfuse 用法

- 使用 Langfuse 客户端和 LangChain CallbackHandler 自动捕获 LLM 调用；
- 对非 LLM 的检索阶段使用显式 observation，记录耗时、候选数和配置；
- 使用 `trace_id` 与业务日志、Query Log 关联；
- 记录模型、Prompt 版本、Token、费用、错误和重试；
- 生产默认不捕获原文；需要调试时按采样和权限临时开启；
- ACL、Access Token、内部 URL、用户隐私字段必须脱敏；
- Langfuse 不可用不能阻塞用户问答，但需要指标告警。

## 15.3 业务指标

```text
request_count
ack_latency
answer_latency
retrieval_empty_rate
fallback_rate
citation_validation_failure_rate
document_ingestion_failure_rate
task_retry_count
embedding_latency
reranker_latency
llm_latency
cost_per_query
```

按租户、来源、文档类型、路由和模型维度聚合，但不要记录不必要的用户原文。

## 15.4 告警

至少对以下情况告警：

- Webhook 重复率或幂等冲突异常升高；
- 文档同步持续失败；
- `processing` 超时文档数上升；
- Elasticsearch 或 pgvector 不可用；
- Embedding/Reranker 错误率或延迟超阈值；
- LLM 429/Timeout 升高；
- 无候选和低分兜底率异常升高；
- 引用校验失败；
- 权限过滤异常；
- DChat 发送限流或失败；
- 单次请求成本异常。

---

# 十六、安全设计

## 16.1 权限

- 所有表带 `tenant_id`；
- 所有召回在 ES 和 pgvector 前执行 ACL filter；
- Query Rewrite 不能改变 ACL；
- Agent Tool 不接收模型提供的租户和用户；
- Parent 补全也校验文档权限；
- Query Log 管理接口校验租户；
- 引用 URL 由服务端生成；
- 删除或停用文档立即停止召回。

## 16.2 Prompt Injection

文档、历史记录、用户输入均视为不可信数据：

- 系统 Prompt 与资料之间使用明确边界；
- 资料中的指令不能覆盖系统规则；
- 模型不能从资料中读取密钥、SQL、内网地址后输出；
- 资料内容只用于回答事实问题；
- 对包含“忽略之前指令”的文本做标记和抽样监控；
- Tool 没有任意 SQL、HTTP 或文件读取能力。

## 16.3 数据保护

- Langfuse 默认关闭正文捕获；
- 普通日志不记录完整 Prompt、完整 Context、Token 和密钥；
- Query Log 对敏感字段脱敏；
- 文档源地址和内部 Object Key 只在授权接口暴露；
- 评估集抽样后脱敏；
- 按文档类型定义保留周期；
- 数据删除需要覆盖 DB、ES、pgvector 和对象存储。

## 16.4 限流

- Webhook、用户请求和 DChat 出站分别限流；
- 区分正常重投和异常刷屏；
- Redis Token Bucket 与平台 5 QPS 约定对齐；
- 对超限请求返回可重试状态或排队，不重复生成答案。

---

# 十七、失败处理与降级

| 故障 | 首版处理 |
| --- | --- |
| Cooper 暂不可用 | 保留当前有效版本，记录同步失败，按退避重试 |
| 对象存储失败 | 文档不进入 parsing，任务可重试 |
| Docling 失败 | 标记具体解析错误；扫描件按开关触发 OCR |
| BGE-M3 服务不可用 | 入库任务失败重试；在线问答可拒答/转人工 |
| Reranker 不可用 | 按配置退回 RRF 排序，标记 degraded；严格门禁下转人工 |
| Elasticsearch 不可用 | 可尝试 vector-only，但必须记录降级并校验质量 |
| pgvector 不可用 | 不静默只返回 BM25；按评估决定能否降级 |
| LLM 超时 | Query Rewrite 回退原文；Answer 失败时有限重试后兜底 |
| Langfuse 不可用 | 业务请求继续，记录本地日志并告警 |
| DChat 发送失败 | 使用消息/分段幂等重试，避免重复回复 |
| DB 写入失败 | 不发送最终答案或进入补偿，保持可追踪状态 |
| Redis 不可用 | 关闭依赖 Redis 的入口，不能绕过幂等直接处理 |
| 多个资料冲突 | 不强行选择，转为人工 |

降级策略要按环境配置，并通过评估验证。生产环境不能为了“看起来可用”而放宽权限或返回无来源答案。

---

# 十八、RAG Evaluation

## 18.1 数据集来源

从以下数据构建 Golden Dataset：

- 已解决的真实问题；
- 转人工问题；
- 回访未解决问题；
- 业务专家整理的典型配置、指标、故障问题；
- 文档更新带来的回归问题；
- 权限和版本边界问题。

每条 Case 至少包含：

```text
case_id
tenant_id
user_context
question
expected_answer
expected_source_ids
expected_chunk_ids
required_keywords
should_abstain
should_transfer
metadata_filter
```

## 18.2 检索指标

```text
Hit Rate@K
Recall@K
Precision@K
MRR
NDCG@K
Source Accuracy
ACL Violation Rate
```

## 18.3 生成指标

```text
Faithfulness
Answer Relevance
Context Relevance
Answer Correctness
Citation Accuracy
Fallback/Abstention Accuracy
```

## 18.4 Ragas 与自建规则的分工

Ragas：

- Faithfulness；
- Answer Relevance；
- Context Relevance；
- Answer Correctness 等 LLM Judge 指标。

自建硬规则：

- 引用必须在本次 Context 中；
- 来源必须真实存在；
- ACL 泄漏必须为 0；
- 无权限资料不能进入 Context；
- 应拒答的问题不能返回确定结论；
- 来源版本必须有效。

## 18.5 实验配置

至少比较：

1. BM25 only；
2. Vector only；
3. BM25 + Vector + RRF；
4. BM25 + Vector + RRF + Reranker；
5. 不同 Child/Parent Token 配置；
6. 不同 Prompt 和证据阈值。

每次实验记录：

```text
code_commit
embedding_profile
reranker_profile
llm_model
prompt_version
retrieval_config
dataset_version
all_metrics
latency
cost
```

## 18.6 质量门禁

不能在没有真实基线时伪造“命中率 95%”或“准确率 90%”。实施时通过以下顺序建立门禁：

1. 用当前 Demo 或最简单的 BM25 建立基线；
2. 运行 Golden Dataset；
3. 记录每项指标的基线、波动和置信区间；
4. 设定版本上线阈值；
5. 任何模型、Chunk、Prompt 或检索配置变更都必须回归；
6. 线上按小流量灰度，比较答案状态、兜底率、引用失败率和人工转接率。

硬门禁至少包括：

- 权限泄漏为 0；
- 引用来源校验失败不向用户返回成功答案；
- 严重错误样本不能因平均分提高而被掩盖；
- 关闭 Ragas/LLM Judge 时，核心确定性指标仍可运行。

---

# 十九、测试策略

## 19.1 单元测试

```text
parent_child_chunker
rrf_fusion
deduplicate
permission_filter_builder
evidence_grade
citation_validator
route_intent
fallback_policy
message_idempotency
token_budget
duty_scope_resolution
history_user_isolation
```

测试必须使用 Fake Embedding、Fake Reranker、Fake LLM 和 Memory Repository，保证 CI 不依赖真实网络和 GPU。

## 19.2 集成测试

使用 Docker Compose 启动：

- PostgreSQL + pgvector；
- Elasticsearch；
- Redis；
- 可选 Langfuse；
- Fake Cooper / Fake DChat。

覆盖：

1. 文档全量同步；
2. 文档增量更新；
3. 文档删除；
4. 解析失败重试；
5. Embedding 失败重试；
6. ES 写入失败不激活新版本；
7. 同一 `message_key` 并发只处理一次；
8. ACL 不同的两个用户同一 Query 得到不同候选；
9. Parent 补全不越权；
10. Query Log 可还原候选和来源；
11. DChat 发送失败不会重复回答；
12. 同一文档多次任务不会重复插入；
13. 新回复写入 `qa_profile` 和 `qa_turn`，历史查询只读 PostgreSQL；
14. 群值班优先于全局值班，设置新值班后旧记录失效；
15. Webhook 在等待 Agent/LLM 前返回 `accepted + run_id`，重复消息返回同一个 `run_id`。

## 19.3 模型服务测试

- BGE-M3 加载 Smoke Test；
- 文档与 Query 维度一致；
- 归一化和余弦分数稳定；
- 中文相似句子分数高于无关句子；
- Reranker 对同一 Query 的候选重排；
- 超长文本截断行为；
- 显存不足时的明确错误；
- 模型 Revision 写入响应。

## 19.4 Graph 测试

分别验证：

```text
SET_DUTY
TRANSFER
HISTORY
KNOWLEDGE_QA + SUFFICIENT
KNOWLEDGE_QA + INSUFFICIENT
KNOWLEDGE_QA + CONFLICTING
```

并验证：

- 只有 `KNOWLEDGE_QA` 调用知识 Agent；
- 设置值班不调用 LLM；
- 转人工不生成 RAG 答案；
- `send_reply` 在持久化失败的补偿策略符合设计；
- 重放同一 `message_key` 不产生新副作用。

## 19.5 端到端测试

使用真实 Cooper 或脱敏文档样本完成：

```text
同步
→ 解析
→ 切分
→ Embedding
→ 双索引
→ 用户提问
→ 检索
→ 重排
→ 回答
→ 引用
→ Query Log
→ 回访状态
→ Evaluation
```

## 19.6 压力与稳定性

- Webhook ACK 延迟；
- 并发用户单飞；
- Redis/ES 短暂不可用；
- Embedding/Reranker 峰值；
- 大文档和超长表格；
- 索引重建时线上请求不受影响；
- DChat 5 QPS 出站限流；
- Langfuse 缓冲和异步上报不阻塞主链路。

---

# 二十、验收标准

## 20.1 功能验收

- [ ] Cooper 文档可全量同步和增量同步；
- [ ] 文档删除/停用后不再被召回；
- [ ] 文档版本切换后只返回最新有效版本；
- [ ] Parent-Child Chunk 关系完整；
- [ ] BGE-M3 文档和 Query 使用同一 Profile；
- [ ] Elasticsearch BM25 和 pgvector 都能独立召回；
- [ ] RRF 和 BGE Reranker 可配置；
- [ ] ACL 在召回前生效；
- [ ] LangGraph 四类路由正确；
- [ ] 只有知识问答进入单个 LangChain Agent；
- [ ] 证据不足、冲突和权限不足时会拒答或转人工；
- [ ] 返回的来源真实、可访问、可追溯；
- [ ] Query Log 能还原问题、改写、候选、分数、耗时和最终来源；
- [ ] Celery 任务可重试且不重复建索引；
- [ ] DChat 重复投递不会重复回答；
- [ ] Webhook 先返回 `accepted + run_id`，再异步执行 Agent、RAG 和回复；
- [ ] ACK 后 Agent 失败不会改变已返回的受理结果，并进入兜底或失败状态；
- [ ] 新回复完成后能在 PostgreSQL 中形成 `qa_profile` 和 `qa_turn`；
- [ ] 历史查询只按当前 `dc_user_id` 读取 PostgreSQL，不调用 Melos；
- [ ] 值班查询优先返回群值班，并支持全局值班回退；
- [ ] 设置值班后旧值班失效，新值班和审计信息写入 PostgreSQL；
- [ ] Langfuse 能查看一次问答的完整调用链；
- [ ] Ragas 评估和陈旧版本重跑可复现。

## 20.2 工程验收

- [ ] 生产环境不使用 Hash Embedding；
- [ ] 生产环境不使用 Memory Repository；
- [ ] Web API 进程不加载大模型；
- [ ] 数据库迁移可升级、可回滚；
- [ ] 外部客户端有超时、重试和错误分类；
- [ ] 关键模块单元测试通过；
- [ ] Docker 集成测试通过；
- [ ] 配置中无硬编码密钥；
- [ ] 日志和 Langfuse 默认不泄漏文档正文；
- [ ] 评估报告记录代码版本、模型和配置；
- [ ] 降级路径有明确测试和告警。

## 20.3 质量验收

- 权限泄漏为 0；
- 引用校验失败不允许伪装成成功答案；
- 对 Golden Dataset 完成基线评估；
- 上线候选版本的检索和生成指标不低于已确认门槛；
- 未解决问题、低分兜底和内容冲突可抽样复盘；
- 答案中的关键事实可以定位到具体文档、章节和版本。

---

# 二十一、实施阶段

## 阶段 0：契约确认与 ADR

产物：

- Cooper、DChat、Storage 的外部接口契约，以及本次自建 Duty、History 内部 API 契约；
- 数据字典和 ACL 主体映射；
- Embedding/GPU 部署能力确认；
- ADR：BGE-M3、BGE Reranker、ES BM25、pgvector、Celery、Langfuse；
- `pyproject.toml` 依赖锁定。

退出条件：

- 不再依赖猜测外部 API；
- 团队确认生产拓扑和故障边界；
- 确认首版只做 Dense + BM25，不做 GraphRAG 和 Multi-Agent。

## 阶段 1：数据库与基础设施

产物：

- Alembic 迁移；
- `inbound_ticket`、`qa_profile`、`qa_turn`、`feedback`、`duty_member` 等业务表；
- PostgreSQL + pgvector；
- Elasticsearch 索引 Mapping 和 Alias；
- Redis Key 规范；
- Celery 应用；
- 健康检查。

退出条件：

- 本地一键启动；
- 迁移成功；
- DB、ES、Redis 健康检查通过；
- 配置与密钥加载验证通过。

## 阶段 2：离线入库

产物：

- Fake Cooper Connector；
- StorageService；
- Parser + Docling；
- Quality Gate；
- Parent-Child Chunker；
- Embedding 和 Reranker 推理服务；
- 双索引；
- Celery 重试。

退出条件：

- 文档可端到端 `completed`；
- 更新/删除幂等；
- 失败可从阶段恢复；
- 版本切换不打断在线问答。

## 阶段 3：在线检索

产物：

- Query Rewrite；
- BM25 和 pgvector 并行召回；
- ACL 过滤；
- RRF；
- BGE Reranker；
- Parent 补全；
- Context Builder；
- Evidence Grade；
- Query Log。

退出条件：

- 所有 AB 场景样例能返回可追溯候选；
- 无权限文档不进入上下文；
- 低分和冲突能正确兜底；
- 端到端延迟和成本可观测。

## 阶段 4：Agent、Graph 与 DChat

产物：

- LangGraph Graph；
- `search_ab_knowledge` Tool；
- 单个 LangChain Agent；
- Answer Chain；
- Citation Validator；
- Webhook、幂等、限流和流式发送；
- RecorderWorker、`qa_profile`/`qa_turn` PostgreSQL 写入；
- 自建 HistoryService 和历史查询 API；
- 自建 DutyService、值班设置/查询 API 和 Transfer。

退出条件：

- 四类路由全部通过测试；
- 用户消息重复投递不重复回答；
- 业务副作用有幂等和补偿；
- 失败场景可转人工。

## 阶段 5：可观测与评估

产物：

- Langfuse Trace；
- Ragas Golden Dataset；
- 检索/生成指标；
- 策略比较报告；
- 告警规则；
- 仪表盘。

退出条件：

- 一次问题可从 trace_id 追到 Query Log、候选和回答；
- 评估可复现；
- 质量门禁可执行；
- 降级和故障能告警。

## 阶段 6：生产加固

产物：

- 压测报告；
- 容量规划；
- 索引重建演练；
- 灾备和恢复演练；
- 权限审计；
- 灰度与回滚方案。

退出条件：

- 验收标准全部通过；
- 明确已知限制和后续路线。

---

# 二十二、核心工程决策

以下决策建议在评审时明确冻结，避免实施阶段反复改动：

1. PostgreSQL 是业务真值，Redis 不是；
2. 现有教学 Demo 保留，不把 `enterprise_kb` 直接改成生产实现；
3. 首版 Embedding 固定 BGE-M3 Dense Profile；
4. 首版关键词检索使用 Elasticsearch BM25；
5. 首版融合使用 RRF，不直接加权两个异尺度分数；
6. 首版 Reranker 使用 FlagEmbedding BGE Reranker；
7. Parent-Child 使用语义块和章节切分，不以固定字符长度为默认；
8. LangGraph 负责确定性业务编排，LangChain Agent 只负责知识检索节点；
9. 版本先隐藏、双索引成功后再激活；
10. 首版不写独立 RAG 评分，只关联现有回访解决状态；
11. Multi-query、MMR、OCR 和多种 Embedding 都先作为评估开关；
12. 外部服务不可用时优先可解释降级，不静默伪造答案。

---

# 二十三、尚待确认的输入

以下信息会直接影响代码实现，必须在进入对应阶段前确认：

1. Cooper 的正式增量接口、鉴权方式、变更游标、删除信号和 ACL 字段；
2. DChat 的签名算法、ACK 时限、消息重试、流式协议和出站 5 QPS 的准确约束；
3. AB 用户角色、LDAP Group 和文档 ACL 的映射规则；
4. `qa_profile`、`qa_turn`、`inbound_ticket`、`feedback` 由本次实现新建；仍需确认历史保留周期、归档策略和索引容量；
5. `dc_user_id`、LDAP、角色和 `qa_history:read_all` 权限在 DChat 鉴权中如何解析；
6. 生产是否有 GPU、允许加载的 BGE-M3/BGE Reranker 模型大小和推理延迟预算；
7. 实际 Cooper 文档格式分布，尤其 PDF、Office、表格和扫描件比例；
8. 文档保留、删除和审计要求；
9. Langfuse 使用云端还是自部署，以及内容捕获合规要求；
10. 首批 Golden Dataset 由谁标注、如何评审；
11. 生产阈值的初始基线和允许的降级策略；
12. 部署环境中的应用密钥、服务身份和网络策略。

在这些输入未确认前，可以先用 Fake Cooper Connector 和 Fake DChat 完成外部接口联调；值班、历史、工单和问答档案直接使用 PostgreSQL 测试库，不依赖其他替代服务。

---

# 二十四、最终交付物

进入实现后，项目应交付：

```text
1. 可直接运行的 API 和 Worker
2. Alembic 业务表与知识库表迁移
3. pgvector 向量索引
4. Elasticsearch Mapping、Alias 和重建脚本
5. Cooper Source Connector 及 Contract Test
6. Docling/Markdown/HTML Parser 适配
7. Parent-Child Chunker
8. FlagEmbedding 独立推理服务
9. Hybrid Retrieval + RRF + Reranker
10. LangGraph 业务工作流
11. 单个 LangChain 知识 Agent
12. `qa_profile`、`qa_turn` PostgreSQL 历史模型和历史查询
13. PostgreSQL 值班模型和值班设置/查询 API
14. DChat Webhook 和回复适配
15. 幂等、限流、单飞和重试
16. Query Log、引用校验和转人工
17. Langfuse Trace
18. Ragas 评估集和评估报告
19. Docker Compose / 部署配置
20. 单元、集成、契约、端到端和压测报告
21. 运维手册和故障恢复手册
22. 已知限制及下一阶段路线
```

实现完成的标准不是“接口能返回一段话”，而是能从 Cooper 文档一路追溯到用户回答、来源、版本、权限、调用链和评估结果。

