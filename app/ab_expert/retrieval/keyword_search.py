"""Elasticsearch BM25 召回。"""

from typing import Any
from uuid import UUID

from app.ab_expert.retrieval.schemas import Candidate, SearchFilters
from app.core.config import settings


class ElasticsearchKeywordSearcher:
    """在现有 Child Chunk 索引上执行 BM25。

    ACL、latest 和 active 条件全部放在 Elasticsearch filter 中，保证无权限
    或旧版本文档不会占用 Top K。索引结果仍会在 Service 中回 PostgreSQL 复核。
    """

    def __init__(
        self,
        *,
        index_alias: str | None = None,
        client: Any | None = None,
    ):
        self.index_alias = index_alias or settings.elasticsearch_index_alias
        self._client_instance = client

    @property
    def client(self) -> Any:
        if self._client_instance is None:
            from elasticsearch import AsyncElasticsearch

            kwargs: dict[str, Any] = {
                "hosts": [settings.elasticsearch_url],
                "verify_certs": settings.elasticsearch_verify_certs,
                "request_timeout": settings.elasticsearch_request_timeout_seconds,
            }
            if settings.elasticsearch_username:
                kwargs["basic_auth"] = (
                    settings.elasticsearch_username,
                    settings.elasticsearch_password,
                )
            self._client_instance = AsyncElasticsearch(**kwargs)
        return self._client_instance

    async def close(self) -> None:
        if self._client_instance is not None:
            await self._client_instance.close()
            self._client_instance = None

    async def search(
        self,
        *,
        query: str,
        tenant_id: str,
        allowed_principals: list[str],
        filters: SearchFilters,
        limit: int,
    ) -> list[Candidate]:
        """返回带 BM25 分数的 Child Chunk 候选。"""
        response = await self.client.search(
            index=self.index_alias,
            query={
                "bool": {
                    "must": [
                        {
                            "multi_match": {
                                "query": query,
                                "fields": [
                                    "title^4",
                                    "heading^3",
                                    "section_path^2",
                                    "content",
                                ],
                                "type": "best_fields",
                            }
                        }
                    ],
                    "filter": self._filters(
                        tenant_id=tenant_id,
                        allowed_principals=allowed_principals,
                        filters=filters,
                    ),
                }
            },
            size=limit,
            _source=[
                "chunk_id",
                "document_id",
                "parent_chunk_id",
                "content",
                "heading",
                "section_path",
                "page_from",
                "page_to",
            ],
        )

        candidates: list[Candidate] = []
        for rank, hit in enumerate(response["hits"]["hits"], start=1):
            source = hit["_source"]
            candidates.append(
                Candidate(
                    chunk_id=UUID(source["chunk_id"]),
                    document_id=UUID(source["document_id"]),
                    content=source.get("content", ""),
                    heading=source.get("heading"),
                    section_path=source.get("section_path") or [],
                    page_from=source.get("page_from"),
                    page_to=source.get("page_to"),
                    parent_chunk_id=(
                        UUID(source["parent_chunk_id"])
                        if source.get("parent_chunk_id")
                        else None
                    ),
                    keyword_score=float(hit.get("_score") or 0.0),
                    keyword_rank=rank,
                    matched_by=["bm25"],
                )
            )
        return candidates

    def _filters(
        self,
        *,
        tenant_id: str,
        allowed_principals: list[str],
        filters: SearchFilters,
    ) -> list[dict[str, Any]]:
        clauses: list[dict[str, Any]] = [
            {"term": {"tenant_id": tenant_id}},
            {"term": {"is_latest": True}},
            {"term": {"is_active": True}},
            {"terms": {"allowed_principals": allowed_principals}},
        ]
        if filters.source_ids:
            clauses.append({"terms": {"source_id": filters.source_ids}})
        if filters.doc_types:
            clauses.append({"terms": {"doc_type": filters.doc_types}})
        if filters.directory_ids:
            clauses.append({"terms": {"directory_id": filters.directory_ids}})
        return clauses
