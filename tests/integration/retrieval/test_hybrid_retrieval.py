"""验证 BM25、pgvector、ACL、RRF、Rerank 和 Parent Context。"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import update

from app.ab_expert.ingestion.connectors.base import PermissionSnapshot, RawDocument
from app.ab_expert.ingestion.connectors.fake_cooper import FakeCooperConnector
from app.ab_expert.ingestion.elasticsearch_store import ElasticsearchChunkStore
from app.ab_expert.ingestion.embedding import DeterministicTestEmbeddingGateway
from app.ab_expert.ingestion.parent_child_chunker import ParentChildChunker
from app.ab_expert.ingestion.parser import AbDocumentParser
from app.ab_expert.ingestion.service import KnowledgeIngestionService
from app.ab_expert.ingestion.storage import LocalStorageService
from app.ab_expert.retrieval.keyword_search import ElasticsearchKeywordSearcher
from app.ab_expert.retrieval.reranker import DeterministicTestReranker
from app.ab_expert.retrieval.schemas import RequestContext, RetrievalOptions
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.models.ab_expert.knowledge import DocumentACL

pytestmark = pytest.mark.integration

TEST_PROFILE = "test_dense_v1"


def raw_document(
    *,
    source_id: str,
    title: str,
    content: str,
    principal_type: str,
    principal_id: str,
) -> RawDocument:
    """构造带指定 ACL 的测试文档。"""
    return RawDocument(
        source_id=source_id,
        source_version="v1",
        title=title,
        content=content.encode(),
        file_type=".md",
        source_uri=f"https://cooper.example/{source_id}",
        directory_id="ab_platform",
        doc_type="troubleshooting",
        source_updated_at=datetime.now(UTC),
        permissions=PermissionSnapshot(
            principals=((principal_type, principal_id, "read"),)
        ),
    )


async def ingest_document(
    session,
    *,
    tmp_path,
    tenant_id: str,
    document: RawDocument,
    alias: str,
) -> None:
    """通过真实 C3 入库链路创建测试数据。"""
    service = KnowledgeIngestionService(
        session,
        connector=FakeCooperConnector([document]),
        storage=LocalStorageService(tmp_path / document.source_id),
        parser=AbDocumentParser(docling_enabled=False),
        chunker=ParentChildChunker(
            parent_min_tokens=20,
            parent_max_tokens=120,
            child_min_tokens=1,
            child_max_tokens=60,
            child_overlap_tokens=10,
        ),
        embedding_gateway=DeterministicTestEmbeddingGateway(
            profile=TEST_PROFILE
        ),
        search_store=ElasticsearchChunkStore(index_alias=alias),
    )
    try:
        sync_result = await service.sync_once(
            tenant_id=tenant_id,
            created_by="c4-test",
        )
        await service.process_document(
            document_id=sync_result.document_ids[0],
            tenant_id=tenant_id,
        )
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_acl_filtering_and_parent_context(db_session, tmp_path) -> None:
    """用户 A/B 同一 Query 只能看到各自 ACL 允许的文档。"""
    tenant_id = f"tenant-{uuid4().hex}"
    alias = f"test-c4-chunks-{uuid4().hex}"
    doc_a = raw_document(
        source_id=f"source-a-{uuid4().hex}",
        title="美东资源调度说明",
        content="""# 美东资源调度

美东环境的实验任务会进入资源调度队列，任务卡住时应检查资源池容量和排队时间。

## 排查步骤

先检查资源池告警，再检查任务优先级。无法确认实时状态时应转值班处理。
""",
        principal_type="group",
        principal_id="ab_platform",
    )
    doc_b = raw_document(
        source_id=f"source-b-{uuid4().hex}",
        title="DSIM 页面报错",
        content="""# DSIM 页面报错

DSIM 页面出现报错时，应检查任务状态和页面字段。资源调度等待不属于当前页面错误。

## 处理步骤

确认任务失败原因，再联系 DSIM 值班人员处理。
""",
        principal_type="group",
        principal_id="dsim_group",
    )

    await ingest_document(
        db_session,
        tmp_path=tmp_path,
        tenant_id=tenant_id,
        document=doc_a,
        alias=alias,
    )
    await ingest_document(
        db_session,
        tmp_path=tmp_path,
        tenant_id=tenant_id,
        document=doc_b,
        alias=alias,
    )

    embedding = DeterministicTestEmbeddingGateway(profile=TEST_PROFILE)
    keyword = ElasticsearchKeywordSearcher(index_alias=alias)
    service = KnowledgeRetrievalService(
        db_session,
        embedding_gateway=embedding,
        reranker=DeterministicTestReranker(),
        keyword_searcher=keyword,
    )

    try:
        user_a = RequestContext(
            tenant_id=tenant_id,
            user_id="user-a",
            username="user.a",
            groups=("ab_platform",),
            trace_id="trace-a",
        )
        user_b = RequestContext(
            tenant_id=tenant_id,
            user_id="user-b",
            username="user.b",
            groups=("dsim_group",),
            trace_id="trace-b",
        )
        result_a = await service.retrieve(
            question="美东任务为什么等待资源调度？",
            context=user_a,
        )
        result_b = await service.retrieve(
            question="DSIM 页面报错怎么排查？",
            context=user_b,
        )

        assert result_a.fallback_reason is None
        assert result_a.evidence
        assert "资源调度" in result_a.context
        assert "DSIM 页面报错" not in result_a.context
        assert any(
            "bm25" in candidate["matched_by"]
            and "vector" in candidate["matched_by"]
            for candidate in result_a.candidate_snapshot
            if candidate["selected"]
        )
        assert any(
            candidate["rrf_score"] > 0
            and candidate["rerank_score"] is not None
            for candidate in result_a.candidate_snapshot
            if candidate["selected"]
        )

        assert result_b.fallback_reason is None
        assert result_b.evidence
        assert "DSIM" in result_b.context
        assert "美东资源调度说明" not in result_b.context
    finally:
        await service.close()
        cleanup_store = ElasticsearchChunkStore(index_alias=alias)
        await cleanup_store.delete_alias_and_index(index_name=f"{alias}-v1")
        await cleanup_store.close()


@pytest.mark.asyncio
async def test_post_verify_rejects_stale_acl_index_result(
    db_session,
    tmp_path,
) -> None:
    """Elasticsearch 仍有旧 ACL 时，PostgreSQL 后置复核必须拒绝候选。"""
    tenant_id = f"tenant-{uuid4().hex}"
    alias = f"test-c4-stale-{uuid4().hex}"
    document = raw_document(
        source_id=f"source-{uuid4().hex}",
        title="资源调度敏感说明",
        content="""# 资源调度

美东资源调度文档只允许 ab_platform 组访问。

## 权限校验

如果权限已经撤销，即使 Elasticsearch 索引尚未刷新，也不能进入上下文。
""",
        principal_type="group",
        principal_id="ab_platform",
    )
    await ingest_document(
        db_session,
        tmp_path=tmp_path,
        tenant_id=tenant_id,
        document=document,
        alias=alias,
    )

    await db_session.execute(
        update(DocumentACL)
        .where(DocumentACL.tenant_id == tenant_id)
        .values(principal_id="blocked_group")
    )
    await db_session.commit()

    service = KnowledgeRetrievalService(
        db_session,
        embedding_gateway=DeterministicTestEmbeddingGateway(
            profile=TEST_PROFILE
        ),
        reranker=DeterministicTestReranker(),
        keyword_searcher=ElasticsearchKeywordSearcher(index_alias=alias),
    )
    try:
        result = await service.retrieve(
            question="美东资源调度怎么排查？",
            context=RequestContext(
                tenant_id=tenant_id,
                user_id="user-a",
                username="user.a",
                groups=("ab_platform",),
                trace_id="trace-stale",
            ),
        )
        assert result.evidence == []
        assert result.fallback_reason == "no_retrieval_results"
        assert result.rejected_candidates
    finally:
        await service.close()
        cleanup_store = ElasticsearchChunkStore(index_alias=alias)
        await cleanup_store.delete_alias_and_index(index_name=f"{alias}-v1")
        await cleanup_store.close()


@pytest.mark.asyncio
async def test_retrieval_strategy_switches_keep_acl_boundary(
    db_session,
    tmp_path,
) -> None:
    """C6 的 BM25-only 和 Vector-only 只改变召回路径，不改变权限。"""
    tenant_id = f"tenant-{uuid4().hex}"
    alias = f"test-c6-strategy-{uuid4().hex}"
    document = raw_document(
        source_id=f"source-{uuid4().hex}",
        title="资源调度策略测试",
        content="""# 资源调度

资源池容量不足时，实验任务需要等待，排查时应检查任务优先级。
""",
        principal_type="group",
        principal_id="ab_platform",
    )
    await ingest_document(
        db_session,
        tmp_path=tmp_path,
        tenant_id=tenant_id,
        document=document,
        alias=alias,
    )

    service = KnowledgeRetrievalService(
        db_session,
        embedding_gateway=DeterministicTestEmbeddingGateway(
            profile=TEST_PROFILE
        ),
        reranker=DeterministicTestReranker(),
        keyword_searcher=ElasticsearchKeywordSearcher(index_alias=alias),
    )
    context = RequestContext(
        tenant_id=tenant_id,
        user_id="strategy-user",
        username="strategy.user",
        groups=("ab_platform",),
        trace_id="trace-strategy",
    )
    try:
        bm25 = await service.retrieve(
            question="资源调度为什么等待？",
            context=context,
            options=RetrievalOptions(
                use_query_rewrite=False,
                use_bm25=True,
                use_vector=False,
                use_reranker=False,
            ),
        )
        vector = await service.retrieve(
            question="资源调度为什么等待？",
            context=context,
            options=RetrievalOptions(
                use_query_rewrite=False,
                use_bm25=False,
                use_vector=True,
                use_reranker=False,
            ),
        )

        assert bm25.retrieval_mode == "bm25"
        assert vector.retrieval_mode == "vector"
        assert all(
            candidate["matched_by"] == ["bm25"]
            for candidate in bm25.candidate_snapshot
        )
        assert all(
            candidate["matched_by"] == ["vector"]
            for candidate in vector.candidate_snapshot
        )
    finally:
        await service.close()
        cleanup_store = ElasticsearchChunkStore(index_alias=alias)
        await cleanup_store.delete_alias_and_index(index_name=f"{alias}-v1")
        await cleanup_store.close()
