"""在真实 PostgreSQL、pgvector 和 Elasticsearch 中验证 C3 入库链路。"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.ab_expert.ingestion.connectors.base import PermissionSnapshot, RawDocument
from app.ab_expert.ingestion.connectors.fake_cooper import FakeCooperConnector
from app.ab_expert.ingestion.elasticsearch_store import ElasticsearchChunkStore
from app.ab_expert.ingestion.embedding import DeterministicTestEmbeddingGateway
from app.ab_expert.ingestion.parent_child_chunker import ParentChildChunker
from app.ab_expert.ingestion.parser import AbDocumentParser
from app.ab_expert.ingestion.service import KnowledgeIngestionService
from app.ab_expert.ingestion.storage import LocalStorageService
from app.models.ab_expert.knowledge import (
    IngestionRun,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
)

pytestmark = pytest.mark.integration


def build_raw_document(*, version: str, source_id: str) -> RawDocument:
    """生成一份足够长、可形成 Parent-Child 的测试 Markdown。"""
    content = f"""# 资源调度说明 {version}

美东资源池中的实验任务会按照优先级进入队列。任务等待时间较长时，应先检查资源池容量，
再检查任务是否存在异常重试。该段内容用于验证解析、章节保留和远程状态判断边界。

## 常见原因

资源不足是常见原因之一，另一个原因是高优先级任务集中提交。排障时必须基于 Cooper 文档，
不能虚构当前资源余量，也不能声称已经替用户修改了后台任务状态。

## 处理步骤

请检查任务状态、排队时间和资源池告警。如果无法从文档确认实时状态，应转当前值班人继续排查。
"""
    return RawDocument(
        source_id=source_id,
        source_version=version,
        title=f"美东资源调度说明 {version}",
        content=content.encode(),
        file_type=".md",
        source_uri=f"https://cooper.example/{source_id}/{version}",
        directory_id="ab_platform",
        doc_type="troubleshooting",
        source_updated_at=datetime.now(UTC),
        permissions=PermissionSnapshot(
            principals=(("group", "ab_platform", "read"),)
        ),
    )


@pytest.mark.asyncio
async def test_document_moves_from_pending_to_completed_and_activates(
    db_session,
    tmp_path,
) -> None:
    """验证快照、解析、Chunk、Embedding、双索引和版本切换。"""
    tenant_id = f"tenant-{uuid4().hex}"
    source_id = f"source-{uuid4().hex}"
    alias = f"test-ab-chunks-{uuid4().hex}"
    search_store = ElasticsearchChunkStore(index_alias=alias)
    storage = LocalStorageService(tmp_path / "storage")
    connector = FakeCooperConnector(
        [build_raw_document(version="v1", source_id=source_id)]
    )
    service = KnowledgeIngestionService(
        db_session,
        connector=connector,
        storage=storage,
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
            tenant_id=tenant_id,
            created_by="tester",
        )
        document_id = sync_result.document_ids[0]
        result = await service.process_document(
            document_id=document_id,
            tenant_id=tenant_id,
        )

        chunk_count = await db_session.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == document_id)
        )
        embedding_count = await db_session.scalar(
            select(func.count())
            .select_from(KnowledgeEmbedding)
            .join(
                KnowledgeChunk,
                KnowledgeEmbedding.chunk_id == KnowledgeChunk.id,
            )
            .where(KnowledgeChunk.document_id == document_id)
        )
        document = await db_session.get(KnowledgeDocument, document_id)
        indexed_count = await search_store.count()
        run_stages = set(
            (
                await db_session.scalars(
                    select(IngestionRun.stage).where(
                        IngestionRun.document_id == document_id
                    )
                )
            ).all()
        )

        assert result.status == "completed"
        assert result.parent_chunks > 0
        assert result.child_chunks > 0
        assert chunk_count == result.parent_chunks + result.child_chunks
        assert embedding_count == result.child_chunks
        assert indexed_count == result.child_chunks
        assert document is not None
        assert document.is_latest is True
        assert document.status == "completed"
        assert run_stages == {
            "parse",
            "chunk",
            "embed",
            "index_vector",
            "index_bm25",
            "activate",
        }

        # 再同步同一版本时必须跳过，不重复创建文档或 Chunk。
        second_sync = await service.sync_once(
            tenant_id=tenant_id,
            created_by="tester",
        )
        assert second_sync.skipped == 1
        assert second_sync.registered == 0

        # v2 激活后，v1 必须失效，Elasticsearch 只保留 v2 为有效版本。
        second_document = await service.register_document(
            tenant_id=tenant_id,
            created_by="tester",
            raw_document=build_raw_document(version="v2", source_id=source_id),
        )
        second_result = await service.process_document(
            document_id=second_document.id,
            tenant_id=tenant_id,
        )
        await db_session.refresh(document)
        await db_session.refresh(second_document)
        latest_search = await search_store.client.search(
            index=alias,
            query={"term": {"is_latest": True}},
            size=100,
        )

        assert second_result.status == "completed"
        assert document.is_latest is False
        assert second_document.is_latest is True
        assert len(latest_search["hits"]["hits"]) == second_result.child_chunks
        assert all(
            "group:ab_platform" in hit["_source"]["allowed_principals"]
            for hit in latest_search["hits"]["hits"]
        )
    finally:
        await search_store.delete_alias_and_index(index_name=f"{alias}-v1")
        await search_store.close()
