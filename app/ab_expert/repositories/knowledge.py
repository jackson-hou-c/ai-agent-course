"""知识文档、Chunk、Embedding、Query Log 和入库任务的 Repository。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.ab_expert.repositories.base import SqlAlchemyRepository
from app.models.ab_expert.knowledge import (
    DocumentACL,
    IngestionRun,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
    KnowledgeQueryLog,
)


class DocumentRepository(SqlAlchemyRepository):
    async def create_version(
        self,
        *,
        tenant_id: str,
        source_type: str,
        source_id: str,
        source_version: str,
        content_hash: str,
        title: str,
        file_type: str,
        created_by: str,
        source_uri: str | None = None,
        object_key: str | None = None,
        doc_type: str | None = None,
        directory_id: str | None = None,
        effective_at: datetime | None = None,
        expires_at: datetime | None = None,
        source_updated_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> KnowledgeDocument:
        document = KnowledgeDocument(
            tenant_id=tenant_id,
            source_type=source_type,
            source_id=source_id,
            source_version=source_version,
            source_uri=source_uri,
            object_key=object_key,
            content_hash=content_hash,
            title=title,
            doc_type=doc_type,
            directory_id=directory_id,
            file_type=file_type,
            effective_at=effective_at,
            expires_at=expires_at,
            source_updated_at=source_updated_at,
            created_by=created_by,
            metadata_json=metadata or {},
        )
        self.session.add(document)
        await self.session.flush()
        return document

    async def get(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
    ) -> KnowledgeDocument | None:
        return await self.session.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.id == document_id,
            )
        )

    async def find_by_source_version(
        self,
        *,
        tenant_id: str,
        source_type: str,
        source_id: str,
        source_version: str,
    ) -> KnowledgeDocument | None:
        return await self.session.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.source_type == source_type,
                KnowledgeDocument.source_id == source_id,
                KnowledgeDocument.source_version == source_version,
            )
        )

    async def get_latest_by_source(
        self,
        *,
        tenant_id: str,
        source_type: str,
        source_id: str,
    ) -> KnowledgeDocument | None:
        return await self.session.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.source_type == source_type,
                KnowledgeDocument.source_id == source_id,
                KnowledgeDocument.is_latest.is_(True),
            )
        )

    async def list(
        self,
        *,
        tenant_id: str,
        latest_only: bool = True,
    ) -> list[KnowledgeDocument]:
        statement = select(KnowledgeDocument).where(
            KnowledgeDocument.tenant_id == tenant_id
        )
        if latest_only:
            statement = statement.where(KnowledgeDocument.is_latest.is_(True))
        statement = statement.order_by(KnowledgeDocument.updated_at.desc())
        return list((await self.session.scalars(statement)).all())

    async def update_stage(
        self,
        *,
        document_id: UUID,
        status: str,
        processing_stage: str,
        error_code: str | None = None,
        error_message: str | None = None,
        increment_retry: bool = False,
    ) -> None:
        values: dict[str, Any] = {
            "status": status,
            "processing_stage": processing_stage,
            "error_code": error_code,
            "error_message": error_message,
        }
        if increment_retry:
            values["retry_count"] = KnowledgeDocument.retry_count + 1

        await self.session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .values(**values)
        )

    async def activate_version(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
    ) -> None:
        target = await self.get(tenant_id=tenant_id, document_id=document_id)
        if target is None:
            raise ValueError(f"knowledge document not found: {document_id}")

        await self.session.execute(
            update(KnowledgeDocument)
            .where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.source_type == target.source_type,
                KnowledgeDocument.source_id == target.source_id,
                KnowledgeDocument.id != document_id,
            )
            .values(is_latest=False)
        )
        await self.session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .values(
                is_latest=True,
                status="completed",
                processing_stage="completed",
                error_code=None,
                error_message=None,
            )
        )

    async def disable(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
    ) -> None:
        await self.session.execute(
            update(KnowledgeDocument)
            .where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.id == document_id,
            )
            .values(
                status="disabled",
                is_latest=False,
            )
        )

    async def deactivate_version(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
    ) -> None:
        """在索引激活失败时撤销数据库 latest 标记。"""
        await self.session.execute(
            update(KnowledgeDocument)
            .where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.id == document_id,
            )
            .values(is_latest=False)
        )

    async def restore_latest(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
    ) -> None:
        """新版本激活失败时恢复旧有效版本。"""
        await self.session.execute(
            update(KnowledgeDocument)
            .where(
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.id == document_id,
            )
            .values(
                is_latest=True,
                status="completed",
                processing_stage="completed",
            )
        )

    async def replace_acls(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
        acls: list[tuple[str, str, str]],
    ) -> None:
        await self.session.execute(
            delete(DocumentACL).where(
                DocumentACL.tenant_id == tenant_id,
                DocumentACL.document_id == document_id,
            )
        )
        for principal_type, principal_id, permission in acls:
            self.session.add(
                DocumentACL(
                    tenant_id=tenant_id,
                    document_id=document_id,
                    principal_type=principal_type,
                    principal_id=principal_id,
                    permission=permission,
                )
            )
        await self.session.flush()


class ChunkRepository(SqlAlchemyRepository):
    async def add_many(self, chunks: list[KnowledgeChunk]) -> None:
        self.session.add_all(chunks)
        await self.session.flush()

    async def replace_document_chunks(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
        chunks: list[KnowledgeChunk],
    ) -> None:
        await self.session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeChunk.document_id == document_id,
            )
        )
        await self.add_many(chunks)

    async def list_by_document(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
        active_only: bool = True,
    ) -> list[KnowledgeChunk]:
        statement = select(KnowledgeChunk).where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.document_id == document_id,
        )
        if active_only:
            statement = statement.where(KnowledgeChunk.is_active.is_(True))
        statement = statement.order_by(
            KnowledgeChunk.chunk_level,
            KnowledgeChunk.chunk_index,
        )
        return list((await self.session.scalars(statement)).all())


class EmbeddingRepository(SqlAlchemyRepository):
    async def upsert_many(self, embeddings: list[KnowledgeEmbedding]) -> None:
        for item in embeddings:
            statement = (
                pg_insert(KnowledgeEmbedding)
                .values(
                    tenant_id=item.tenant_id,
                    chunk_id=item.chunk_id,
                    embedding_profile=item.embedding_profile,
                    embedding_model=item.embedding_model,
                    model_revision=item.model_revision,
                    vector_dimension=item.vector_dimension,
                    embedding=item.embedding,
                    normalized=item.normalized,
                )
                .on_conflict_do_update(
                    constraint="uq_knowledge_embedding_chunk_profile",
                    set_={
                        "embedding_model": item.embedding_model,
                        "model_revision": item.model_revision,
                        "vector_dimension": item.vector_dimension,
                        "embedding": item.embedding,
                        "normalized": item.normalized,
                    },
                )
            )
            await self.session.execute(statement)

    async def vector_search(
        self,
        *,
        tenant_id: str,
        embedding_profile: str,
        query_embedding: list[float],
        limit: int,
    ) -> list[tuple[UUID, float]]:
        distance = KnowledgeEmbedding.embedding.cosine_distance(query_embedding)
        statement = (
            select(
                KnowledgeEmbedding.chunk_id,
                (1 - distance).label("score"),
            )
            .where(
                KnowledgeEmbedding.tenant_id == tenant_id,
                KnowledgeEmbedding.embedding_profile == embedding_profile,
            )
            .order_by(distance)
            .limit(limit)
        )
        rows = await self.session.execute(statement)
        return [(chunk_id, float(score)) for chunk_id, score in rows]


class KnowledgeQueryLogRepository(SqlAlchemyRepository):
    async def get_by_message_key(
        self,
        *,
        tenant_id: str,
        message_key: str,
    ) -> KnowledgeQueryLog | None:
        """按租户和消息幂等键读取已有 Query Log。

        Worker 可能在 Query Log 已提交、Webhook 尚未标记 done 之间退出。
        重试时先读取已有记录，避免同一轮问答出现多条审计记录。
        """
        return await self.session.scalar(
            select(KnowledgeQueryLog).where(
                KnowledgeQueryLog.tenant_id == tenant_id,
                KnowledgeQueryLog.message_key == message_key,
            )
        )

    async def create(
        self,
        *,
        trace_id: str,
        tenant_id: str,
        user_id: str,
        question: str,
        answer_status: str,
        message_key: str | None = None,
        ticket_id: UUID | None = None,
        channel_id: str | None = None,
        rewritten_question: str | None = None,
        intent: str | None = None,
        metadata_filter: dict[str, Any] | None = None,
        retrieval_mode: str | None = None,
        candidate_k: int | None = None,
        final_k: int | None = None,
        candidate_snapshot: list[dict[str, Any]] | None = None,
        selected_chunk_ids: list[UUID] | None = None,
        answer: str | None = None,
        citations: list[dict[str, Any]] | None = None,
        fallback_reason: str | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        stage_timings: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        cost: Decimal | None = None,
        langfuse_trace_id: str | None = None,
    ) -> KnowledgeQueryLog:
        query_log = KnowledgeQueryLog(
            trace_id=trace_id,
            langfuse_trace_id=langfuse_trace_id,
            tenant_id=tenant_id,
            user_id=user_id,
            message_key=message_key,
            ticket_id=ticket_id,
            channel_id=channel_id,
            question=question,
            rewritten_question=rewritten_question,
            intent=intent,
            metadata_filter=metadata_filter or {},
            retrieval_mode=retrieval_mode,
            candidate_k=candidate_k,
            final_k=final_k,
            candidate_snapshot=candidate_snapshot or [],
            selected_chunk_ids=selected_chunk_ids or [],
            answer=answer,
            answer_status=answer_status,
            citations=citations or [],
            fallback_reason=fallback_reason,
            model=model,
            prompt_version=prompt_version,
            stage_timings=stage_timings or {},
            latency_ms=latency_ms,
            cost=cost,
        )
        self.session.add(query_log)
        await self.session.flush()
        return query_log


class IngestionRunRepository(SqlAlchemyRepository):
    async def start(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
        stage: str,
        attempt: int = 1,
    ) -> IngestionRun:
        run = IngestionRun(
            tenant_id=tenant_id,
            document_id=document_id,
            stage=stage,
            attempt=attempt,
            status="running",
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def finish(
        self,
        *,
        run_id: UUID,
        status: str,
        metrics: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_detail: str | None = None,
    ) -> None:
        await self.session.execute(
            update(IngestionRun)
            .where(IngestionRun.id == run_id)
            .values(
                status=status,
                metrics=metrics or {},
                error_code=error_code,
                error_detail=error_detail,
                finished_at=datetime.now().astimezone(),
            )
        )

    async def fail_running(
        self,
        *,
        document_id: UUID,
        error_code: str,
        error_detail: str,
    ) -> None:
        """把文档遗留的 running 阶段统一标记为失败。

        某个阶段抛异常时事务会回滚到上一个提交点。该方法保证不会留下
        永远处于 running 的 Ingestion Run。
        """
        await self.session.execute(
            update(IngestionRun)
            .where(
                IngestionRun.document_id == document_id,
                IngestionRun.status == "running",
            )
            .values(
                status="failed",
                error_code=error_code,
                error_detail=error_detail,
                finished_at=datetime.now().astimezone(),
            )
        )
