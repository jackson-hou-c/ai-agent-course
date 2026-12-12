"""pgvector 召回和 PostgreSQL ACL/版本后置复核。"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.retrieval.schemas import Candidate, SearchFilters
from app.models.ab_expert.knowledge import (
    DocumentACL,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
)


@dataclass(frozen=True)
class AccessibleChunk:
    """通过 PostgreSQL 状态和 ACL 复核的 Chunk 与文档。"""

    chunk: KnowledgeChunk
    document: KnowledgeDocument


class PostgresChunkStore:
    """在 PostgreSQL 中完成向量召回、ACL 过滤和后置复核。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def vector_search(
        self,
        *,
        tenant_id: str,
        embedding_profile: str,
        query_embedding: list[float],
        allowed_principals: list[str],
        filters: SearchFilters,
        limit: int,
    ) -> list[Candidate]:
        """执行带 ACL、版本和文档状态过滤的 pgvector 查询。

        过滤条件与 ORDER BY 位于同一条 SQL，确保无权限或失效文档不会占用
        Top K，不是先向量召回全库再在应用层丢弃。
        """
        distance = KnowledgeEmbedding.embedding.cosine_distance(query_embedding)
        statement = (
            select(
                KnowledgeChunk,
                KnowledgeDocument,
                1 - distance,
            )
            .join(
                KnowledgeEmbedding,
                KnowledgeEmbedding.chunk_id == KnowledgeChunk.id,
            )
            .join(
                KnowledgeDocument,
                KnowledgeDocument.id == KnowledgeChunk.document_id,
            )
            .where(*self._eligibility_conditions(
                tenant_id=tenant_id,
                allowed_principals=allowed_principals,
                filters=filters,
            ))
            .where(
                KnowledgeEmbedding.embedding_profile == embedding_profile,
                KnowledgeEmbedding.tenant_id == tenant_id,
            )
            .order_by(distance)
            .limit(limit)
        )

        rows = (await self.session.execute(statement)).all()
        candidates: list[Candidate] = []
        for rank, (chunk, document, score) in enumerate(rows, start=1):
            candidates.append(
                Candidate(
                    chunk_id=chunk.id,
                    document_id=document.id,
                    content=chunk.content,
                    heading=chunk.heading,
                    section_path=chunk.section_path,
                    page_from=chunk.page_from,
                    page_to=chunk.page_to,
                    parent_chunk_id=chunk.parent_chunk_id,
                    metadata=self._document_metadata(document),
                    vector_score=float(score),
                    vector_rank=rank,
                    matched_by=["vector"],
                )
            )
        return candidates

    async def hydrate_accessible(
        self,
        *,
        tenant_id: str,
        chunk_ids: list[UUID],
        allowed_principals: list[str],
        filters: SearchFilters,
        chunk_levels: tuple[str, ...] = ("child",),
    ) -> dict[UUID, AccessibleChunk]:
        """按 Chunk ID 回 PostgreSQL 复核最终可访问 Chunk。

        Elasticsearch 索引可能短暂滞后，因此这里重新读取文档状态、版本和
        ACL，并用 PostgreSQL 中的最新正文和 metadata 覆盖检索结果。
        """
        if not chunk_ids:
            return {}

        statement = (
            select(KnowledgeChunk, KnowledgeDocument)
            .join(
                KnowledgeDocument,
                KnowledgeDocument.id == KnowledgeChunk.document_id,
            )
            .where(
                KnowledgeChunk.id.in_(chunk_ids),
                *self._eligibility_conditions(
                    tenant_id=tenant_id,
                    allowed_principals=allowed_principals,
                    filters=filters,
                    chunk_levels=chunk_levels,
                ),
            )
        )
        rows = (await self.session.execute(statement)).all()
        return {
            chunk.id: AccessibleChunk(chunk=chunk, document=document)
            for chunk, document in rows
        }

    def _eligibility_conditions(
        self,
        *,
        tenant_id: str,
        allowed_principals: list[str],
        filters: SearchFilters,
        chunk_levels: tuple[str, ...] = ("child",),
    ) -> list:
        acl_by_type: dict[str, list[str]] = {}
        for principal in allowed_principals:
            principal_type, _, principal_id = principal.partition(":")
            if principal_id:
                acl_by_type.setdefault(principal_type, []).append(principal_id)

        principal_conditions = [
            and_(
                DocumentACL.principal_type == principal_type,
                DocumentACL.principal_id.in_(principal_ids),
            )
            for principal_type, principal_ids in acl_by_type.items()
        ]
        acl_exists = exists().where(
            and_(
                DocumentACL.tenant_id == tenant_id,
                DocumentACL.document_id == KnowledgeDocument.id,
                DocumentACL.permission == "read",
                or_(*principal_conditions) if principal_conditions else False,
            )
        )

        conditions = [
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeDocument.tenant_id == tenant_id,
            KnowledgeChunk.chunk_level.in_(chunk_levels),
            KnowledgeChunk.is_active.is_(True),
            KnowledgeDocument.status == "completed",
            KnowledgeDocument.is_latest.is_(True),
            or_(
                KnowledgeDocument.effective_at.is_(None),
                KnowledgeDocument.effective_at <= func.now(),
            ),
            or_(
                KnowledgeDocument.expires_at.is_(None),
                KnowledgeDocument.expires_at > func.now(),
            ),
            acl_exists,
        ]
        if filters.source_ids:
            conditions.append(KnowledgeDocument.source_id.in_(filters.source_ids))
        if filters.doc_types:
            conditions.append(KnowledgeDocument.doc_type.in_(filters.doc_types))
        if filters.directory_ids:
            conditions.append(
                KnowledgeDocument.directory_id.in_(filters.directory_ids)
            )
        return conditions

    def _document_metadata(self, document: KnowledgeDocument) -> dict:
        return {
            "source_id": document.source_id,
            "source_type": document.source_type,
            "doc_type": document.doc_type,
            "directory_id": document.directory_id,
            "version": document.source_version,
            "source_uri": document.source_uri,
            "title": document.title,
        }
