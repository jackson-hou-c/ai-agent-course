"""使用本地 C3 演示数据和确定性测试模型执行一次 C4 Hybrid Retrieval。

该脚本验证：
1. Elasticsearch BM25；
2. pgvector 向量召回；
3. ACL 前置过滤与 PostgreSQL 后置复核；
4. RRF 融合；
5. Reranker 接口；
6. Parent Chunk 补全和 Context 构建。

测试向量 Profile 为 test_dense_v1，不能用于 BGE-M3 检索质量评估。
"""

import asyncio
import json

from app.ab_expert.ingestion.embedding import DeterministicTestEmbeddingGateway
from app.ab_expert.retrieval.keyword_search import ElasticsearchKeywordSearcher
from app.ab_expert.retrieval.reranker import DeterministicTestReranker
from app.ab_expert.retrieval.schemas import RequestContext
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.core.config import settings
from app.db.session import AsyncSessionLocal


async def main() -> None:
    """执行 C4 查询并输出结构化结果。"""
    context = RequestContext(
        tenant_id=settings.ab_expert_tenant_id,
        user_id="c4-demo-user",
        username="c4.demo",
        groups=("ab_platform",),
        trace_id="c4-demo-trace",
    )

    async with AsyncSessionLocal() as session:
        service = KnowledgeRetrievalService(
            session,
            embedding_gateway=DeterministicTestEmbeddingGateway(
                profile="test_dense_v1"
            ),
            reranker=DeterministicTestReranker(),
            keyword_searcher=ElasticsearchKeywordSearcher(),
        )
        try:
            result = await service.retrieve(
                question="美东任务为什么等待资源调度？",
                context=context,
            )
        finally:
            await service.close()

    print(
        json.dumps(
            result.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
