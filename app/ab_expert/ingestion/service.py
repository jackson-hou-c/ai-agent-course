"""文档同步与离线入库编排服务。"""

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.ingestion.connectors.base import (
    ChangeAction,
    ChangePage,
    RawDocument,
    SourceConnector,
)
from app.ab_expert.ingestion.elasticsearch_store import ElasticsearchChunkStore
from app.ab_expert.ingestion.embedding import (
    EmbeddingGateway,
    HttpEmbeddingGateway,
)
from app.ab_expert.ingestion.parent_child_chunker import ParentChildChunker
from app.ab_expert.ingestion.parser import AbDocumentParser
from app.ab_expert.ingestion.quality_gate import DocumentQualityGate
from app.ab_expert.ingestion.storage import LocalStorageService, StorageService
from app.ab_expert.repositories import (
    ChunkRepository,
    DocumentRepository,
    EmbeddingRepository,
    IngestionRunRepository,
)
from app.core.exceptions import AppException, ErrorCode
from app.models.ab_expert.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
)

STAGE_ERROR_CODES = {
    "parse": "INGESTION_FAILED",
    "chunk": "CHUNK_FAILED",
    "embed": "EMBEDDING_FAILED",
    "index_vector": "VECTOR_INDEX_FAILED",
    "index_bm25": "BM25_INDEX_FAILED",
    "activate": "ACTIVATION_FAILED",
}


@dataclass(frozen=True)
class SyncResult:
    """一次增量同步的处理摘要。"""

    discovered: int
    registered: int
    skipped: int
    disabled: int
    document_ids: list[UUID]
    next_cursor: str | None


@dataclass(frozen=True)
class IngestionResult:
    """单文档处理结果。"""

    document_id: UUID
    status: str
    stage: str
    parent_chunks: int = 0
    child_chunks: int = 0
    indexed_chunks: int = 0
    error_code: str | None = None
    error_message: str | None = None


class KnowledgeIngestionService:
    """负责把来源文档从 pending 推进到 completed。

    事务原则：
    - PostgreSQL 文档、Chunk、Embedding 和阶段状态分短事务提交；
    - 外部存储和 Elasticsearch 调用放在数据库事务外；
    - 新版本双索引成功后才切换 latest；
    - 任一步失败都保留明确阶段和错误，不静默标记 completed。
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        connector: SourceConnector | None,
        storage: StorageService | None = None,
        parser: AbDocumentParser | None = None,
        quality_gate: DocumentQualityGate | None = None,
        chunker: ParentChildChunker | None = None,
        embedding_gateway: EmbeddingGateway | None = None,
        search_store: ElasticsearchChunkStore | None = None,
    ):
        self.session = session
        self.connector = connector
        self.storage = storage or LocalStorageService()
        self.parser = parser or AbDocumentParser()
        self.quality_gate = quality_gate or DocumentQualityGate()
        self.chunker = chunker or ParentChildChunker()
        self.embedding_gateway = embedding_gateway or HttpEmbeddingGateway()
        self.search_store = search_store or ElasticsearchChunkStore()

        self.documents = DocumentRepository(session)
        self.chunks = ChunkRepository(session)
        self.embeddings = EmbeddingRepository(session)
        self.runs = IngestionRunRepository(session)

    async def close(self) -> None:
        """释放本服务持有的 Elasticsearch 客户端连接。"""
        await self.search_store.close()

    async def sync_once(
        self,
        *,
        tenant_id: str,
        created_by: str,
        cursor: str | None = None,
        limit: int = 100,
    ) -> SyncResult:
        """拉取一页来源变更并登记文档快照。

        本方法只做同步登记，不执行解析和 Embedding。Celery 会为每个新文档
        投递独立处理任务，避免一个来源同步请求长时间占用 Worker。
        """
        if self.connector is None:
            raise RuntimeError("当前入库服务没有配置 SourceConnector")

        page: ChangePage = await self.connector.list_changes(
            cursor=cursor,
            limit=limit,
        )
        document_ids: list[UUID] = []
        registered = 0
        skipped = 0
        disabled = 0

        for change in page.changes:
            if change.action == ChangeAction.UPSERT:
                existing = await self.documents.find_by_source_version(
                    tenant_id=tenant_id,
                    source_type="cooper",
                    source_id=change.source_id,
                    source_version=change.source_version,
                )
                if existing is not None:
                    skipped += 1
                    document_ids.append(existing.id)
                    continue

                raw_document = await self.connector.fetch_document(
                    source_id=change.source_id,
                    source_version=change.source_version,
                )
                document = await self.register_document(
                    tenant_id=tenant_id,
                    created_by=created_by,
                    raw_document=raw_document,
                )
                registered += 1
                document_ids.append(document.id)
            elif change.action in {ChangeAction.DELETE, ChangeAction.DISABLE}:
                if await self.disable_latest(
                    tenant_id=tenant_id,
                    source_id=change.source_id,
                ):
                    disabled += 1

        return SyncResult(
            discovered=len(page.changes),
            registered=registered,
            skipped=skipped,
            disabled=disabled,
            document_ids=document_ids,
            next_cursor=page.next_cursor,
        )

    async def register_document(
        self,
        *,
        tenant_id: str,
        created_by: str,
        raw_document: RawDocument,
    ) -> KnowledgeDocument:
        """保存快照、文档版本和 ACL，供后续 Celery 任务处理。"""
        existing = await self.documents.find_by_source_version(
            tenant_id=tenant_id,
            source_type="cooper",
            source_id=raw_document.source_id,
            source_version=raw_document.source_version,
        )
        if existing is not None:
            return existing

        object_key = await self.storage.put_document(
            tenant_id=tenant_id,
            source_type="cooper",
            source_id=raw_document.source_id,
            source_version=raw_document.source_version,
            file_type=raw_document.file_type,
            content=raw_document.content,
        )
        document = await self.documents.create_version(
            tenant_id=tenant_id,
            source_type="cooper",
            source_id=raw_document.source_id,
            source_version=raw_document.source_version,
            content_hash=self._hash_bytes(raw_document.content),
            title=raw_document.title,
            file_type=raw_document.file_type,
            created_by=created_by,
            source_uri=raw_document.source_uri,
            object_key=object_key,
            doc_type=raw_document.doc_type,
            directory_id=raw_document.directory_id,
            source_updated_at=raw_document.source_updated_at,
        )
        await self.documents.replace_acls(
            tenant_id=tenant_id,
            document_id=document.id,
            acls=list(raw_document.permissions.principals),
        )
        await self.session.commit()
        return document

    async def process_document(
        self,
        *,
        document_id: UUID,
        tenant_id: str | None = None,
    ) -> IngestionResult:
        """执行解析、切分、Embedding、双索引和版本激活。"""
        document = await self._get_or_raise(
            document_id,
            tenant_id=tenant_id,
        )
        if document.status == "completed" and document.is_latest:
            existing_chunks = await self.chunks.list_by_document(
                tenant_id=document.tenant_id,
                document_id=document.id,
            )
            parent_count = sum(
                1 for chunk in existing_chunks if chunk.chunk_level == "parent"
            )
            child_count = sum(
                1 for chunk in existing_chunks if chunk.chunk_level == "child"
            )
            return IngestionResult(
                document_id=document.id,
                status=document.status,
                stage=document.processing_stage,
                parent_chunks=parent_count,
                child_chunks=child_count,
                indexed_chunks=child_count,
            )

        try:
            parsed_document, quality_result = await self._parse_stage(document)
            if not quality_result.ok:
                return await self._fail_document(
                    document=document,
                    stage="parse",
                    error_code=quality_result.error_code or "PARSE_FAILED",
                    error_message="；".join(quality_result.errors),
                )

            parent_chunks, child_chunks = await self._chunk_stage(
                document=document,
                parsed_document=parsed_document,
            )
            embedding_batch = await self._embedding_stage(
                document=document,
                child_chunks=child_chunks,
            )
            await self._vector_index_stage(
                document=document,
                child_chunks=child_chunks,
                embedding_batch=embedding_batch,
            )
            await self._index_stage(
                document=document,
                child_chunks=child_chunks,
            )
            await self._activate_stage(document=document)

            return IngestionResult(
                document_id=document.id,
                status="completed",
                stage="completed",
                parent_chunks=len(parent_chunks),
                child_chunks=len(child_chunks),
                indexed_chunks=len(child_chunks),
            )
        except Exception as exc:
            await self.session.rollback()
            return await self._fail_document(
                document=document,
                stage=document.processing_stage,
                error_code=STAGE_ERROR_CODES.get(
                    document.processing_stage,
                    "INGESTION_FAILED",
                ),
                error_message=str(exc)[:1000],
            )

    async def disable_latest(
        self,
        *,
        tenant_id: str,
        source_id: str,
    ) -> bool:
        """停用最新版本并同步关闭 Elasticsearch 召回。"""
        document = await self.documents.get_latest_by_source(
            tenant_id=tenant_id,
            source_type="cooper",
            source_id=source_id,
        )
        if document is None:
            return False

        await self.documents.disable(
            tenant_id=tenant_id,
            document_id=document.id,
        )
        await self.session.commit()
        await self.search_store.deactivate_document(
            tenant_id=tenant_id,
            document_id=document.id,
        )
        return True

    async def _parse_stage(self, document: KnowledgeDocument):
        """执行解析并记录质量指标。"""
        await self._set_progress(document, status="processing", stage="parse")
        run = await self.runs.start(
            tenant_id=document.tenant_id,
            document_id=document.id,
            stage="parse",
        )
        await self.session.commit()

        try:
            content = await self.storage.read_document(document.object_key or "")
            with tempfile.TemporaryDirectory(prefix="ab-ingest-") as temp_dir:
                file_path = Path(temp_dir) / f"source{document.file_type}"
                file_path.write_bytes(content)
                parsed_document = await asyncio.to_thread(
                    self.parser.parse,
                    file_path=file_path,
                    tenant_id=document.tenant_id,
                    created_by=document.created_by,
                )
            quality_result = self.quality_gate.check(parsed_document)
            await self.runs.finish(
                run_id=run.id,
                status="completed" if quality_result.ok else "failed",
                metrics=quality_result.metrics,
                error_code=quality_result.error_code,
                error_detail="；".join(quality_result.errors) or None,
            )
            await self.session.commit()
            return parsed_document, quality_result
        except Exception:
            await self.session.rollback()
            raise

    async def _chunk_stage(self, *, document, parsed_document):
        """生成 Parent-Child Chunk 并持久化。"""
        await self._set_progress(document, status="processing", stage="chunk")
        run = await self.runs.start(
            tenant_id=document.tenant_id,
            document_id=document.id,
            stage="chunk",
        )
        await self.session.commit()

        result = self.chunker.split(parsed_document)
        if not result.parents or not result.children:
            raise RuntimeError("Parent-Child Chunk 结果为空")

        parent_models: list[KnowledgeChunk] = []
        for draft in result.parents:
            parent_models.append(
                KnowledgeChunk(
                    tenant_id=document.tenant_id,
                    document_id=document.id,
                    chunk_level="parent",
                    chunk_index=draft.chunk_index,
                    content=draft.content,
                    content_hash=draft.content_hash,
                    heading=draft.heading,
                    section_path=list(draft.section_path),
                    page_from=draft.page_from,
                    page_to=draft.page_to,
                    token_count=draft.token_count,
                    strategy="parent_child",
                    metadata_json=draft.metadata,
                )
            )

        await self.chunks.replace_document_chunks(
            tenant_id=document.tenant_id,
            document_id=document.id,
            chunks=parent_models,
        )

        child_models: list[KnowledgeChunk] = []
        for draft in result.children:
            parent = parent_models[draft.parent_index]
            child_models.append(
                KnowledgeChunk(
                    tenant_id=document.tenant_id,
                    document_id=document.id,
                    parent_chunk_id=parent.id,
                    chunk_level="child",
                    chunk_index=draft.chunk_index,
                    content=draft.content,
                    content_hash=draft.content_hash,
                    heading=draft.heading,
                    section_path=list(draft.section_path),
                    page_from=draft.page_from,
                    page_to=draft.page_to,
                    token_count=draft.token_count,
                    strategy="parent_child",
                    metadata_json=draft.metadata,
                )
            )
        await self.chunks.add_many(child_models)
        await self.runs.finish(
            run_id=run.id,
            status="completed",
            metrics={
                "parent_chunks": len(parent_models),
                "child_chunks": len(child_models),
            },
        )
        await self.session.commit()
        return parent_models, child_models

    async def _embedding_stage(self, *, document, child_chunks):
        """批量生成 Child Embedding。"""
        await self._set_progress(document, status="processing", stage="embed")
        run = await self.runs.start(
            tenant_id=document.tenant_id,
            document_id=document.id,
            stage="embed",
        )
        await self.session.commit()

        batch = await self.embedding_gateway.embed_documents(
            [chunk.content for chunk in child_chunks]
        )
        await self.runs.finish(
            run_id=run.id,
            status="completed",
            metrics={
                "embedding_count": len(batch.vectors),
                "dimension": batch.dimension,
                "profile": batch.profile,
            },
        )
        await self.session.commit()
        return batch

    async def _vector_index_stage(
        self,
        *,
        document,
        child_chunks,
        embedding_batch,
    ):
        """将 Embedding 写入 PostgreSQL/pgvector 并记录独立阶段。"""
        await self._set_progress(
            document,
            status="processing",
            stage="index_vector",
        )
        run = await self.runs.start(
            tenant_id=document.tenant_id,
            document_id=document.id,
            stage="index_vector",
        )
        await self.session.commit()

        embedding_models = [
            KnowledgeEmbedding(
                tenant_id=document.tenant_id,
                chunk_id=chunk.id,
                embedding_profile=embedding_batch.profile,
                embedding_model=embedding_batch.model,
                model_revision=embedding_batch.model_revision,
                vector_dimension=embedding_batch.dimension,
                embedding=vector,
                normalized=True,
            )
            for chunk, vector in zip(
                child_chunks,
                embedding_batch.vectors,
                strict=True,
            )
        ]
        await self.embeddings.upsert_many(embedding_models)
        await self.runs.finish(
            run_id=run.id,
            status="completed",
            metrics={
                "embedding_count": len(embedding_models),
                "dimension": embedding_batch.dimension,
                "profile": embedding_batch.profile,
            },
        )
        await self.session.commit()

    async def _index_stage(self, *, document, child_chunks):
        """写入 Elasticsearch BM25 索引并校验 Chunk 数量。"""
        await self._set_progress(document, status="processing", stage="index_bm25")
        run = await self.runs.start(
            tenant_id=document.tenant_id,
            document_id=document.id,
            stage="index_bm25",
        )
        await self.session.commit()

        acl_principals = await self._load_acl_principals(document)
        indexed = await self.search_store.bulk_upsert(
            chunks=child_chunks,
            document=document,
            acl_principals=acl_principals,
        )
        if indexed != len(child_chunks):
            raise RuntimeError(
                f"Elasticsearch 写入数量不一致：expected={len(child_chunks)}, actual={indexed}"
            )

        await self.runs.finish(
            run_id=run.id,
            status="completed",
            metrics={"indexed_chunks": indexed},
        )
        await self.session.commit()

    async def _activate_stage(self, *, document):
        """双索引完成后切换数据库版本和 Elasticsearch latest 标记。"""
        await self._set_progress(document, status="processing", stage="activate")
        previous = await self.documents.get_latest_by_source(
            tenant_id=document.tenant_id,
            source_type=document.source_type,
            source_id=document.source_id,
        )
        run = await self.runs.start(
            tenant_id=document.tenant_id,
            document_id=document.id,
            stage="activate",
        )
        await self.session.commit()

        await self.documents.activate_version(
            tenant_id=document.tenant_id,
            document_id=document.id,
        )
        await self.session.commit()

        try:
            await self.search_store.activate_document(
                tenant_id=document.tenant_id,
                source_id=document.source_id,
                document_id=document.id,
            )
        except Exception:
            # Elasticsearch 激活失败时撤销新版本，并尽量恢复上一个有效版本。
            await self.documents.deactivate_version(
                tenant_id=document.tenant_id,
                document_id=document.id,
            )
            if previous is not None and previous.id != document.id:
                await self.documents.restore_latest(
                    tenant_id=document.tenant_id,
                    document_id=previous.id,
                )
            await self.session.commit()
            raise

        await self.runs.finish(
            run_id=run.id,
            status="completed",
            metrics={"activated_document_id": str(document.id)},
        )
        await self.session.commit()

    async def _fail_document(
        self,
        *,
        document: KnowledgeDocument,
        stage: str,
        error_code: str,
        error_message: str,
    ) -> IngestionResult:
        """记录失败阶段，供 Celery 重试和运维排查。"""
        await self.runs.fail_running(
            document_id=document.id,
            error_code=error_code,
            error_detail=error_message,
        )
        await self.documents.update_stage(
            document_id=document.id,
            status="failed",
            processing_stage=stage,
            error_code=error_code,
            error_message=error_message,
            increment_retry=True,
        )
        await self.session.commit()
        return IngestionResult(
            document_id=document.id,
            status="failed",
            stage=stage,
            error_code=error_code,
            error_message=error_message,
        )

    async def _set_progress(
        self,
        document: KnowledgeDocument,
        *,
        status: str,
        stage: str,
    ) -> None:
        await self.documents.update_stage(
            document_id=document.id,
            status=status,
            processing_stage=stage,
        )
        document.status = status
        document.processing_stage = stage

    async def _get_or_raise(
        self,
        document_id: UUID,
        *,
        tenant_id: str | None,
    ) -> KnowledgeDocument:
        from app.core.config import settings

        document = await self.documents.get(
            tenant_id=tenant_id or settings.ab_expert_tenant_id,
            document_id=document_id,
        )
        if document is None:
            raise AppException(
                message="知识文档不存在",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
                data={"document_id": str(document_id)},
            )
        return document

    async def _load_acl_principals(
        self,
        document: KnowledgeDocument,
    ) -> list[str]:
        from sqlalchemy import select

        from app.models.ab_expert.knowledge import DocumentACL

        rows = await self.session.scalars(
            select(DocumentACL).where(
                DocumentACL.tenant_id == document.tenant_id,
                DocumentACL.document_id == document.id,
            )
        )
        return [
            f"{row.principal_type}:{row.principal_id}"
            for row in rows
            if row.permission == "read"
        ]

    def _hash_bytes(self, content: bytes) -> str:
        import hashlib

        return hashlib.sha256(content).hexdigest()
