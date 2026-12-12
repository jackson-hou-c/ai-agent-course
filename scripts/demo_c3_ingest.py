"""离线执行一份 C3 入库演示，便于在没有模型服务时检查双索引。

本脚本使用 Fake Cooper、本地快照存储和确定性测试 Embedding：
1. 验证完整入库状态机；
2. 写入 Parent-Child Chunk；
3. 写入 pgvector 元数据和 Elasticsearch BM25 文档；
4. 激活最新文档版本。

确定性测试向量不能用于 RAG 质量评估。如果需要验证 Worker 调用 `/embed`
真实推理服务，请使用 `scripts.enqueue_c3_demo`。
"""

import asyncio
import json
from datetime import UTC, datetime

from app.ab_expert.ingestion.connectors.base import PermissionSnapshot, RawDocument
from app.ab_expert.ingestion.connectors.fake_cooper import FakeCooperConnector
from app.ab_expert.ingestion.elasticsearch_store import ElasticsearchChunkStore
from app.ab_expert.ingestion.embedding import DeterministicTestEmbeddingGateway
from app.ab_expert.ingestion.parent_child_chunker import ParentChildChunker
from app.ab_expert.ingestion.parser import AbDocumentParser
from app.ab_expert.ingestion.service import KnowledgeIngestionService
from app.ab_expert.ingestion.storage import LocalStorageService
from app.core.config import settings
from app.db.session import AsyncSessionLocal

DEMO_MARKDOWN = """# 美东环境资源调度

美东环境的 AB 实验任务会进入统一资源队列。资源紧张时，任务可能需要等待。

## 常见原因

任务长时间等待可能由资源池容量不足、高优先级任务集中提交或资源调度异常导致。

## 排查步骤

先检查任务状态和排队时间，再检查资源池告警。无法确认实时状态时，应转当前值班人继续处理。
"""

DEMO_SOURCE_VERSION = "v2"


async def main() -> None:
    """执行一次完整 C3 入库并输出可检查的文档标识。"""
    source_id = "demo-c3-resource-scheduling"
    source_version = DEMO_SOURCE_VERSION
    raw_document = RawDocument(
        source_id=source_id,
        source_version=source_version,
        title="美东环境资源调度",
        content=DEMO_MARKDOWN.encode(),
        file_type=".md",
        source_uri="https://cooper.example/demo/ab-resource-scheduling",
        directory_id="ab_platform",
        doc_type="troubleshooting",
        source_updated_at=datetime.now(UTC),
        permissions=PermissionSnapshot(
            principals=(("group", "ab_platform", "read"),)
        ),
    )
    connector = FakeCooperConnector([raw_document])
    search_store = ElasticsearchChunkStore()

    async with AsyncSessionLocal() as session:
        service = KnowledgeIngestionService(
            session,
            connector=connector,
            storage=LocalStorageService(),
            parser=AbDocumentParser(docling_enabled=False),
            chunker=ParentChildChunker(
                parent_min_tokens=20,
                parent_max_tokens=120,
                child_min_tokens=1,
                child_max_tokens=60,
                child_overlap_tokens=10,
            ),
            embedding_gateway=DeterministicTestEmbeddingGateway(),
            search_store=search_store,
        )
        try:
            sync_result = await service.sync_once(
                tenant_id=settings.ab_expert_tenant_id,
                created_by="c3-demo",
            )
            result = await service.process_document(
                document_id=sync_result.document_ids[0],
                tenant_id=settings.ab_expert_tenant_id,
            )
            output = {
                "tenant_id": settings.ab_expert_tenant_id,
                "source_id": source_id,
                "source_version": source_version,
                "document_id": str(result.document_id),
                "status": result.status,
                "stage": result.stage,
                "parent_chunks": result.parent_chunks,
                "child_chunks": result.child_chunks,
                "indexed_chunks": result.indexed_chunks,
                "elasticsearch_alias": settings.elasticsearch_index_alias,
            }
        finally:
            await service.close()

    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
