"""Celery 文档入库任务。"""

import asyncio
from uuid import UUID

from celery.exceptions import SoftTimeLimitExceeded

from app.ab_expert.ingestion.elasticsearch_store import ElasticsearchChunkStore
from app.ab_expert.ingestion.embedding import HttpEmbeddingGateway
from app.ab_expert.ingestion.parent_child_chunker import ParentChildChunker
from app.ab_expert.ingestion.parser import build_ab_document_parser
from app.ab_expert.ingestion.quality_gate import DocumentQualityGate
from app.ab_expert.ingestion.service import KnowledgeIngestionService
from app.ab_expert.ingestion.storage import LocalStorageService
from app.ab_expert.tasks.celery_app import celery_app
from app.core.config import settings
from app.db.session import AsyncSessionLocal

RETRYABLE_ERROR_CODES = {
    "CHUNK_FAILED",
    "INGESTION_FAILED",
    "EMBEDDING_FAILED",
    "VECTOR_INDEX_FAILED",
    "BM25_INDEX_FAILED",
    "ACTIVATION_FAILED",
}


async def _process_document(
    document_id: UUID,
    tenant_id: str,
) -> dict:
    """在独立异步数据库会话中执行一次完整入库。"""
    async with AsyncSessionLocal() as session:
        service = KnowledgeIngestionService(
            session,
            connector=None,
            storage=LocalStorageService(),
            parser=build_ab_document_parser(),
            quality_gate=DocumentQualityGate(),
            chunker=ParentChildChunker(
                parent_min_tokens=settings.rag_parent_min_tokens,
                parent_max_tokens=settings.rag_parent_max_tokens,
                child_min_tokens=settings.rag_child_min_tokens,
                child_max_tokens=settings.rag_child_max_tokens,
                child_overlap_tokens=settings.rag_child_overlap_tokens,
            ),
            embedding_gateway=HttpEmbeddingGateway(),
            search_store=ElasticsearchChunkStore(),
        )

        try:
            result = await service.process_document(
                document_id=document_id,
                tenant_id=tenant_id,
            )
            return {
                "document_id": str(result.document_id),
                "status": result.status,
                "stage": result.stage,
                "parent_chunks": result.parent_chunks,
                "child_chunks": result.child_chunks,
                "indexed_chunks": result.indexed_chunks,
                "error_code": result.error_code,
                "error_message": result.error_message,
            }
        finally:
            await service.close()


@celery_app.task(
    bind=True,
    name="ab_expert.process_knowledge_document",
    max_retries=3,
)
def process_knowledge_document(
    self,
    *,
    document_id: str,
    tenant_id: str | None = None,
) -> dict:
    """Celery 入口：处理一个已登记的知识文档版本。

    只有可恢复的通用入库错误才自动重试。解析质量失败等确定性错误直接
    返回 failed，避免反复消耗 Embedding 和模型资源。
    """
    try:
        result = asyncio.run(
            _process_document(
                document_id=UUID(document_id),
                tenant_id=tenant_id or settings.ab_expert_tenant_id,
            )
        )
    except SoftTimeLimitExceeded:
        raise RuntimeError("知识文档处理超过 Celery 软超时时间") from None

    if (
        result["status"] == "failed"
        and result["error_code"] in RETRYABLE_ERROR_CODES
        and self.request.retries < self.max_retries
    ):
        raise self.retry(
            exc=RuntimeError(result["error_message"] or "知识文档处理失败"),
            countdown=30 * (self.request.retries + 1),
        )
    return result
