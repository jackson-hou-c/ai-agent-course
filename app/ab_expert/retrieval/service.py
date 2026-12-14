"""AB实验小专家 Hybrid Retrieval 主编排服务。"""

import asyncio
import time
from dataclasses import asdict
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.ingestion.embedding import (
    EmbeddingGateway,
    HttpEmbeddingGateway,
)
from app.ab_expert.observability import NoopTraceRecorder, TraceRecorder
from app.ab_expert.retrieval.context_builder import ContextBuilder, SelectedEvidence
from app.ab_expert.retrieval.fusion import RRFFuser
from app.ab_expert.retrieval.keyword_search import ElasticsearchKeywordSearcher
from app.ab_expert.retrieval.permissions import PermissionResolver
from app.ab_expert.retrieval.postgres import PostgresChunkStore
from app.ab_expert.retrieval.query_rewrite import (
    AbQueryRewriter,
    QueryRewriteResult,
)
from app.ab_expert.retrieval.reranker import HttpRerankerGateway, RerankerGateway
from app.ab_expert.retrieval.schemas import (
    Candidate,
    RequestContext,
    RetrievalOptions,
    RetrievalResponse,
    SearchFilters,
)
from app.core.config import settings
from app.models.ab_expert.knowledge import KnowledgeDocument


class KnowledgeRetrievalService:
    """执行 ACL 过滤、BM25、pgvector、RRF、Rerank 和 Context 构建。

    安全边界：
    - 权威 ACL 和版本保存在 PostgreSQL；
    - Elasticsearch 查询也带相同 allowed_principals；
    - 两路召回后按 Chunk ID 回 PostgreSQL 再次复核；
    - 只有复核通过的 Child 才允许进入 Reranker 和 Context。
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        embedding_gateway: EmbeddingGateway | None = None,
        reranker: RerankerGateway | None = None,
        keyword_searcher: ElasticsearchKeywordSearcher | None = None,
        postgres_store: PostgresChunkStore | None = None,
        query_rewriter: AbQueryRewriter | None = None,
        context_builder: ContextBuilder | None = None,
        tracer: TraceRecorder | None = None,
    ):
        self.embedding_gateway = embedding_gateway or HttpEmbeddingGateway()
        self.reranker = reranker or HttpRerankerGateway()
        self.keyword_searcher = (
            keyword_searcher or ElasticsearchKeywordSearcher()
        )
        self.postgres_store = postgres_store or PostgresChunkStore(session)
        self.query_rewriter = query_rewriter or AbQueryRewriter()
        self.context_builder = context_builder or ContextBuilder()
        self.permission_resolver = PermissionResolver()
        self.fuser = RRFFuser(k=settings.rag_rrf_k)
        self.tracer = tracer or NoopTraceRecorder()

    async def close(self) -> None:
        """释放 Elasticsearch Search Client。"""
        await self.keyword_searcher.close()

    async def retrieve(
        self,
        *,
        question: str,
        context: RequestContext,
        filters: SearchFilters | None = None,
        top_k: int | None = None,
        options: RetrievalOptions | None = None,
    ) -> RetrievalResponse:
        """执行一次完整的混合检索。"""
        filters = filters or SearchFilters()
        options = options or RetrievalOptions()
        final_k = min(top_k or settings.rag_final_k, settings.rag_final_k)
        allowed_principals = self.permission_resolver.resolve(context)
        timings: dict[str, float] = {}
        degraded_reasons: list[str] = []

        with self.tracer.stage(
            name="query_rewrite",
            metadata={"enabled": options.use_query_rewrite},
            input_value=self.tracer.content(question),
        ) as observation:
            started = time.perf_counter()
            rewrite = (
                self.query_rewriter.rewrite(question)
                if options.use_query_rewrite
                else QueryRewriteResult(
                    original_query=question,
                    rewritten_query=question,
                )
            )
            timings["rewrite_ms"] = (time.perf_counter() - started) * 1000
            observation.update(
                output=self.tracer.content(
                    {"rewritten_query": rewrite.rewritten_query}
                ),
                metadata={"elapsed_ms": timings["rewrite_ms"]},
            )

        started = time.perf_counter()
        keyword_task = (
            self._keyword_search(
                query=rewrite.rewritten_query,
                tenant_id=context.tenant_id,
                allowed_principals=allowed_principals,
                filters=filters,
            )
            if options.use_bm25
            else asyncio.sleep(0, result=[])
        )
        vector_task = (
            self._vector_search(
                query=rewrite.rewritten_query,
                context=context,
                allowed_principals=allowed_principals,
                filters=filters,
            )
            if options.use_vector
            else asyncio.sleep(0, result=[])
        )
        keyword_result, vector_result = await asyncio.gather(
            keyword_task,
            vector_task,
            return_exceptions=True,
        )
        timings["recall_ms"] = (time.perf_counter() - started) * 1000

        keyword_candidates: list[Candidate] = []
        vector_candidates: list[Candidate] = []
        if isinstance(keyword_result, Exception):
            degraded_reasons.append("bm25_unavailable")
        else:
            keyword_candidates = keyword_result
        if isinstance(vector_result, Exception):
            degraded_reasons.append("vector_unavailable")
        else:
            vector_candidates = vector_result

        with self.tracer.stage(
            name="postgres_acl_version_revalidation",
            metadata={
                "input_candidate_count": (
                    len(keyword_candidates) + len(vector_candidates)
                )
            },
        ) as observation:
            started = time.perf_counter()
            verified_candidates, rejected_candidates = (
                await self._post_verify_candidates(
                    candidates=keyword_candidates + vector_candidates,
                    context=context,
                    allowed_principals=allowed_principals,
                    filters=filters,
                )
            )
            timings["post_verify_ms"] = (time.perf_counter() - started) * 1000
            observation.update(
                metadata={
                    "verified_candidate_count": len(verified_candidates),
                    "rejected_candidate_count": len(rejected_candidates),
                    "elapsed_ms": timings["post_verify_ms"],
                }
            )

        keyword_verified = [
            candidate
            for candidate in verified_candidates
            if candidate.keyword_rank is not None
        ]
        vector_verified = [
            candidate
            for candidate in verified_candidates
            if candidate.vector_rank is not None
        ]
        keyword_verified.sort(key=lambda item: item.keyword_rank or 0)
        vector_verified.sort(key=lambda item: item.vector_rank or 0)

        with self.tracer.stage(
            name="rrf_fusion",
            metadata={
                "keyword_candidate_count": len(keyword_verified),
                "vector_candidate_count": len(vector_verified),
                "rrf_k": settings.rag_rrf_k,
            },
        ) as observation:
            started = time.perf_counter()
            fused = self.fuser.fuse(keyword_verified, vector_verified)
            timings["rrf_ms"] = (time.perf_counter() - started) * 1000
            observation.update(
                output={
                    "fused_candidate_count": len(fused),
                    "top_rrf_score": fused[0].rrf_score if fused else None,
                },
                metadata={"elapsed_ms": timings["rrf_ms"]},
            )
        rerank_by_chunk_id: dict = {}

        fallback_reason: str | None = None
        reranker_used = False
        reranked: list[Candidate] = []

        if not fused:
            fallback_reason = "no_retrieval_results"
        else:
            with self.tracer.stage(
                name="reranker",
                as_type="retriever",
                metadata={
                    "enabled": options.use_reranker,
                    "input_candidate_count": len(fused),
                },
            ) as observation:
                started = time.perf_counter()
                if options.use_reranker:
                    try:
                        reranked = await self.reranker.rerank(
                            query=rewrite.rewritten_query,
                            candidates=fused,
                            top_n=final_k,
                        )
                        rerank_by_chunk_id = {
                            candidate.chunk_id: candidate
                            for candidate in reranked
                        }
                        reranker_used = True
                    except Exception:
                        degraded_reasons.append("reranker_unavailable")
                        reranked = fused[:final_k]
                else:
                    reranked = fused[:final_k]
                    degraded_reasons.append("reranker_disabled")
                timings["rerank_ms"] = (
                    time.perf_counter() - started
                ) * 1000
                observation.update(
                    output={
                        "reranked_count": len(reranked),
                        "top_rerank_score": (
                            reranked[0].rerank_score if reranked else None
                        ),
                        "used": reranker_used,
                    },
                    metadata={
                        "elapsed_ms": timings["rerank_ms"],
                        "degraded_reasons": degraded_reasons,
                    },
                )

            if (
                reranker_used
                and reranked
            ):
                above_threshold = [
                    candidate
                    for candidate in reranked
                    if (candidate.rerank_score or 0.0)
                    >= settings.rag_min_rerank_score
                ]
                if above_threshold:
                    reranked = above_threshold
                else:
                    fallback_reason = "top_score_below_threshold"

        # RRF 会生成新的 Candidate，Reranker 再返回带分数的副本。这里回填到
        # fused 候选上，保证 candidate_snapshot 能同时还原两阶段分数。
        for candidate in fused:
            reranked_candidate = rerank_by_chunk_id.get(candidate.chunk_id)
            if reranked_candidate is not None:
                candidate.rerank_score = reranked_candidate.rerank_score
                candidate.rerank_rank = reranked_candidate.rerank_rank

        evidence = []
        sources = []
        context_text = ""
        with self.tracer.stage(
            name="parent_context_build",
            metadata={"selected_candidate_count": len(reranked)},
        ) as observation:
            started = time.perf_counter()
            if not fallback_reason:
                selected = await self._load_selected_evidence(
                    candidates=reranked,
                    context=context,
                    allowed_principals=allowed_principals,
                    filters=filters,
                )
                built = self.context_builder.build(
                    selected=selected,
                    max_tokens=settings.rag_context_max_tokens,
                )
                evidence = built.evidence
                sources = built.sources
                context_text = built.context
                if not evidence:
                    fallback_reason = "no_accessible_evidence"
            timings["context_ms"] = (time.perf_counter() - started) * 1000
            observation.update(
                output={
                    "evidence_count": len(evidence),
                    "context_length": len(context_text),
                    "fallback_reason": fallback_reason,
                },
                metadata={"elapsed_ms": timings["context_ms"]},
            )

        selected_ids = {item.child_chunk_id for item in evidence}
        snapshot = self._candidate_snapshot(
            candidates=fused,
            selected_ids=selected_ids,
        )
        for item in rejected_candidates:
            item["selected"] = False

        if degraded_reasons and fallback_reason is None:
            # 降级仍可回答，但必须让调用方和 Query Log 知道当前少了一路能力。
            timings["degraded"] = 1.0

        return RetrievalResponse(
            original_query=question,
            rewritten_query=rewrite.rewritten_query,
            evidence=evidence,
            context=context_text,
            sources=sources,
            fallback_reason=fallback_reason,
            candidate_snapshot=snapshot,
            rejected_candidates=rejected_candidates,
            stage_timings=timings,
            embedding_profile=getattr(
                self.embedding_gateway,
                "profile",
                settings.embedding_profile,
            ),
            reranker_used=reranker_used,
            retrieval_mode=options.mode_name,
        )

    async def _keyword_search(
        self,
        *,
        query: str,
        tenant_id: str,
        allowed_principals: list[str],
        filters: SearchFilters,
    ) -> list[Candidate]:
        """执行 BM25，并把候选数量与耗时写入 Langfuse Retriever Stage。"""
        with self.tracer.stage(
            name="elasticsearch_bm25",
            as_type="retriever",
            metadata={"candidate_k": settings.rag_bm25_candidate_k},
        ) as observation:
            started = time.perf_counter()
            candidates = await self.keyword_searcher.search(
                query=query,
                tenant_id=tenant_id,
                allowed_principals=allowed_principals,
                filters=filters,
                limit=settings.rag_bm25_candidate_k,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            observation.update(
                output={"candidate_count": len(candidates)},
                metadata={"elapsed_ms": elapsed_ms},
            )
            return candidates

    async def _vector_search(
        self,
        *,
        query: str,
        context: RequestContext,
        allowed_principals: list[str],
        filters: SearchFilters,
    ) -> list[Candidate]:
        with self.tracer.stage(
            name="pgvector_vector_search",
            as_type="retriever",
            metadata={"candidate_k": settings.rag_vector_candidate_k},
        ) as observation:
            started = time.perf_counter()
            query_embedding = await self.embedding_gateway.embed_query(query)
            profile = getattr(
                self.embedding_gateway,
                "profile",
                settings.embedding_profile,
            )
            candidates = await self.postgres_store.vector_search(
                tenant_id=context.tenant_id,
                embedding_profile=profile,
                query_embedding=query_embedding,
                allowed_principals=allowed_principals,
                filters=filters,
                limit=settings.rag_vector_candidate_k,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            observation.update(
                output={
                    "candidate_count": len(candidates),
                    "embedding_profile": profile,
                },
                metadata={"elapsed_ms": elapsed_ms},
            )
            return candidates

    async def _post_verify_candidates(
        self,
        *,
        candidates: list[Candidate],
        context: RequestContext,
        allowed_principals: list[str],
        filters: SearchFilters,
    ) -> tuple[list[Candidate], list[dict[str, Any]]]:
        """合并两路候选并回 PostgreSQL 校验 ACL、版本和最新正文。"""
        deduped: dict = {}
        for candidate in candidates:
            existing = deduped.get(candidate.chunk_id)
            if existing is None:
                deduped[candidate.chunk_id] = candidate
                continue
            existing.keyword_score = max(
                existing.keyword_score,
                candidate.keyword_score,
            )
            existing.vector_score = max(
                existing.vector_score,
                candidate.vector_score,
            )
            existing.keyword_rank = existing.keyword_rank or candidate.keyword_rank
            existing.vector_rank = existing.vector_rank or candidate.vector_rank
            for source in candidate.matched_by:
                if source not in existing.matched_by:
                    existing.matched_by.append(source)

        accessible = await self.postgres_store.hydrate_accessible(
            tenant_id=context.tenant_id,
            chunk_ids=list(deduped),
            allowed_principals=allowed_principals,
            filters=filters,
        )
        verified: list[Candidate] = []
        rejected: list[dict[str, Any]] = []

        for chunk_id, candidate in deduped.items():
            accessible_chunk = accessible.get(chunk_id)
            if accessible_chunk is None:
                rejected.append(
                    {
                        "chunk_id": str(chunk_id),
                        "document_id": str(candidate.document_id),
                        "rejected_reason": "acl_or_version_revalidation_failed",
                        "matched_by": candidate.matched_by,
                    }
                )
                continue

            chunk = accessible_chunk.chunk
            document = accessible_chunk.document
            candidate.content = chunk.content
            candidate.heading = chunk.heading
            candidate.section_path = chunk.section_path
            candidate.page_from = chunk.page_from
            candidate.page_to = chunk.page_to
            candidate.parent_chunk_id = chunk.parent_chunk_id
            candidate.metadata = self._document_metadata(document)
            verified.append(candidate)
        return verified, rejected

    async def _load_selected_evidence(
        self,
        *,
        candidates: list[Candidate],
        context: RequestContext,
        allowed_principals: list[str],
        filters: SearchFilters,
    ) -> list[SelectedEvidence]:
        """补全 Parent 章节，并再次校验最终证据访问权限。"""
        child_map = await self.postgres_store.hydrate_accessible(
            tenant_id=context.tenant_id,
            chunk_ids=[candidate.chunk_id for candidate in candidates],
            allowed_principals=allowed_principals,
            filters=filters,
            chunk_levels=("child",),
        )
        parent_ids = [
            candidate.parent_chunk_id
            for candidate in candidates
            if candidate.parent_chunk_id is not None
        ]
        parent_map = await self.postgres_store.hydrate_accessible(
            tenant_id=context.tenant_id,
            chunk_ids=parent_ids,
            allowed_principals=allowed_principals,
            filters=filters,
            chunk_levels=("parent",),
        )

        selected: list[SelectedEvidence] = []
        for candidate in candidates:
            accessible_child = child_map.get(candidate.chunk_id)
            if accessible_child is None:
                continue
            parent = None
            if candidate.parent_chunk_id:
                accessible_parent = parent_map.get(candidate.parent_chunk_id)
                parent = accessible_parent.chunk if accessible_parent else None
            selected.append(
                SelectedEvidence(
                    child=accessible_child.chunk,
                    parent=parent,
                    document=accessible_child.document,
                    candidate=candidate,
                )
            )
        return selected

    def _candidate_snapshot(
        self,
        *,
        candidates: list[Candidate],
        selected_ids: set,
    ) -> list[dict[str, Any]]:
        snapshot = []
        for candidate in candidates:
            item = asdict(candidate)
            item["chunk_id"] = str(candidate.chunk_id)
            item["document_id"] = str(candidate.document_id)
            item["parent_chunk_id"] = (
                str(candidate.parent_chunk_id)
                if candidate.parent_chunk_id
                else None
            )
            item["selected"] = candidate.chunk_id in selected_ids
            snapshot.append(item)
        return snapshot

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
