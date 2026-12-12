"""知识 Chunk 的 Elasticsearch BM25 索引写入客户端。"""

from typing import Any
from uuid import UUID

from app.core.config import settings
from app.models.ab_expert.knowledge import KnowledgeChunk


class ElasticsearchChunkStore:
    """维护 Child Chunk 的 BM25 索引和版本激活状态。

    PostgreSQL 仍然是版本和 ACL 真值。本类只负责让 Elasticsearch 索引与
    PostgreSQL 的 Chunk 状态保持同步，检索时仍需要召回后复核。
    """

    def __init__(
        self,
        *,
        index_alias: str | None = None,
        url: str | None = None,
        username: str = "",
        password: str = "",
        verify_certs: bool | None = None,
        request_timeout: float | None = None,
    ):
        self.index_alias = index_alias or settings.elasticsearch_index_alias
        self.url = url or settings.elasticsearch_url
        self.username = username or settings.elasticsearch_username
        self.password = password or settings.elasticsearch_password
        self.verify_certs = (
            settings.elasticsearch_verify_certs
            if verify_certs is None
            else verify_certs
        )
        self.request_timeout = (
            request_timeout or settings.elasticsearch_request_timeout_seconds
        )
        self._client_instance: Any = None

    @property
    def client(self) -> Any:
        """延迟创建 AsyncElasticsearch，避免 API 启动强制安装 rag extra。"""
        if self._client_instance is None:
            from elasticsearch import AsyncElasticsearch

            kwargs: dict[str, Any] = {
                "hosts": [self.url],
                "verify_certs": self.verify_certs,
                "request_timeout": self.request_timeout,
            }
            if self.username:
                kwargs["basic_auth"] = (self.username, self.password)
            self._client_instance = AsyncElasticsearch(**kwargs)
        return self._client_instance

    async def close(self) -> None:
        if self._client_instance is not None:
            await self._client_instance.close()
            self._client_instance = None

    async def ensure_index(self) -> str:
        """创建带 Alias 的首个 Chunk 索引。

        如果 Alias 已存在，认为索引已初始化。后续真正的零停机重建可以创建
        新版本索引并通过 Alias 原子切换。
        """
        if await self.client.indices.exists_alias(name=self.index_alias):
            # Mapping 只做向后兼容的新增字段同步，确保已有本地索引也能获得
            # directory_id 等 C4 过滤字段。
            await self.client.indices.put_mapping(
                index=self.index_alias,
                properties=self._mapping()["properties"],
            )
            return self.index_alias

        index_name = f"{self.index_alias}-v1"
        if not await self.client.indices.exists(index=index_name):
            await self.client.indices.create(
                index=index_name,
                mappings=self._mapping(),
                aliases={self.index_alias: {"is_write_index": True}},
            )
        return index_name

    async def bulk_upsert(
        self,
        *,
        chunks: list[KnowledgeChunk],
        document: Any,
        acl_principals: list[str],
    ) -> int:
        """批量写入 Child Chunk。

        只有 Child 进入 BM25 索引；Parent Chunk 仍保存在 PostgreSQL，
        等召回后按 parent_chunk_id 补全。
        """
        if not chunks:
            return 0

        from elasticsearch.helpers import async_bulk

        await self.ensure_index()
        actions = [
            {
                "_op_type": "index",
                "_index": self.index_alias,
                "_id": str(chunk.id),
                "_source": self._chunk_source(
                    chunk=chunk,
                    document=document,
                    acl_principals=acl_principals,
                ),
            }
            for chunk in chunks
            if chunk.chunk_level == "child"
        ]
        success_count, errors = await async_bulk(
            self.client,
            actions=actions,
            refresh="wait_for",
            raise_on_error=False,
        )
        if errors:
            raise RuntimeError(f"Elasticsearch Bulk 写入失败：{errors[:3]}")
        return int(success_count)

    async def activate_document(
        self,
        *,
        tenant_id: str,
        source_id: str,
        document_id: UUID,
    ) -> None:
        """将旧版本文档标为非最新，并把目标版本标为最新有效。"""
        await self.ensure_index()
        await self.client.update_by_query(
            index=self.index_alias,
            query={
                "bool": {
                    "filter": [
                        {"term": {"tenant_id": tenant_id}},
                        {"term": {"source_id": source_id}},
                    ],
                    "must_not": [{"term": {"document_id": str(document_id)}}],
                }
            },
            script={
                "source": "ctx._source.is_latest=false; ctx._source.is_active=false",
                "lang": "painless",
            },
            conflicts="proceed",
            refresh=True,
        )
        await self.client.update_by_query(
            index=self.index_alias,
            query={
                "bool": {
                    "filter": [
                        {"term": {"tenant_id": tenant_id}},
                        {"term": {"document_id": str(document_id)}},
                    ]
                }
            },
            script={
                "source": "ctx._source.is_latest=true; ctx._source.is_active=true",
                "lang": "painless",
            },
            conflicts="proceed",
            refresh=True,
        )

    async def deactivate_document(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
    ) -> None:
        """文档停用或删除时从召回集合中移除。"""
        await self.ensure_index()
        await self.client.update_by_query(
            index=self.index_alias,
            query={
                "bool": {
                    "filter": [
                        {"term": {"tenant_id": tenant_id}},
                        {"term": {"document_id": str(document_id)}},
                    ]
                }
            },
            script={
                "source": "ctx._source.is_latest=false; ctx._source.is_active=false",
                "lang": "painless",
            },
            conflicts="proceed",
            refresh=True,
        )

    async def count(self) -> int:
        """返回索引中的 Chunk 数量，用于入库后对账。"""
        await self.ensure_index()
        result = await self.client.count(index=self.index_alias)
        return int(result["count"])

    async def delete_alias_and_index(self, *, index_name: str) -> None:
        """测试清理入口，删除指定真实索引及其 Alias。"""
        if await self.client.indices.exists(index=index_name):
            await self.client.indices.delete(index=index_name)

    def _mapping(self) -> dict[str, Any]:
        return {
            "properties": {
                "chunk_id": {"type": "keyword"},
                "document_id": {"type": "keyword"},
                "parent_chunk_id": {"type": "keyword"},
                "tenant_id": {"type": "keyword"},
                "source_id": {"type": "keyword"},
                "source_type": {"type": "keyword"},
                "doc_type": {"type": "keyword"},
                "directory_id": {"type": "keyword"},
                "version": {"type": "keyword"},
                "is_latest": {"type": "boolean"},
                "is_active": {"type": "boolean"},
                "allowed_principals": {"type": "keyword"},
                "title": {"type": "text"},
                "heading": {"type": "text"},
                "section_path": {"type": "text"},
                "content": {"type": "text"},
                "chunk_index": {"type": "integer"},
                "page_from": {"type": "integer"},
                "page_to": {"type": "integer"},
            }
        }

    def _chunk_source(
        self,
        *,
        chunk: KnowledgeChunk,
        document: Any,
        acl_principals: list[str],
    ) -> dict[str, Any]:
        return {
            "chunk_id": str(chunk.id),
            "document_id": str(chunk.document_id),
            "parent_chunk_id": (
                str(chunk.parent_chunk_id) if chunk.parent_chunk_id else None
            ),
            "tenant_id": chunk.tenant_id,
            "source_id": document.source_id,
            "source_type": document.source_type,
            "doc_type": document.doc_type,
            "directory_id": document.directory_id,
            "version": document.source_version,
            "is_latest": document.is_latest,
            "is_active": chunk.is_active,
            "allowed_principals": acl_principals,
            "title": document.title,
            "heading": chunk.heading,
            "section_path": chunk.section_path,
            "content": chunk.content,
            "chunk_index": chunk.chunk_index,
            "page_from": chunk.page_from,
            "page_to": chunk.page_to,
        }
