"""离线验证 C4 权限主体、Query Rewrite、RRF 和上下文构建。"""

from uuid import uuid4

import pytest

from app.ab_expert.retrieval.context_builder import ContextBuilder, SelectedEvidence
from app.ab_expert.retrieval.fusion import RRFFuser
from app.ab_expert.retrieval.permissions import PermissionResolver
from app.ab_expert.retrieval.query_rewrite import AbQueryRewriter
from app.ab_expert.retrieval.reranker import DeterministicTestReranker
from app.ab_expert.retrieval.schemas import Candidate, RequestContext
from app.models.ab_expert.knowledge import KnowledgeChunk, KnowledgeDocument


def build_candidate(content: str, *, keyword_rank=None, vector_rank=None) -> Candidate:
    """构造一个测试候选。"""
    return Candidate(
        chunk_id=uuid4(),
        document_id=uuid4(),
        content=content,
        keyword_rank=keyword_rank,
        vector_rank=vector_rank,
        keyword_score=1.0 if keyword_rank else 0.0,
        vector_score=0.8 if vector_rank else 0.0,
        matched_by=(
            (["bm25"] if keyword_rank else [])
            + (["vector"] if vector_rank else [])
        ),
    )


def test_permission_resolver_builds_all_principal_types() -> None:
    principals = PermissionResolver().resolve(
        RequestContext(
            tenant_id="tenant-1",
            user_id="u1",
            username="user.one",
            roles=("user", "admin"),
            groups=("ab_platform",),
            orgs=("experiment",),
        )
    )

    assert principals == [
        "user:u1",
        "role:user",
        "role:admin",
        "group:ab_platform",
        "org:experiment",
    ]


def test_query_rewriter_adds_ab_business_terms() -> None:
    result = AbQueryRewriter().rewrite("美东任务为什么一直卡住？")

    assert result.environment == "美东"
    assert "排查" in result.rewritten_query
    assert "美东" in result.rewritten_query


def test_rrf_does_not_add_raw_bm25_and_vector_scores() -> None:
    keyword = build_candidate("资源调度", keyword_rank=1)
    vector_same = Candidate(
        chunk_id=keyword.chunk_id,
        document_id=keyword.document_id,
        content=keyword.content,
        vector_rank=1,
        vector_score=0.9,
        matched_by=["vector"],
    )

    fused = RRFFuser(k=60).fuse([keyword], [vector_same])

    assert len(fused) == 1
    assert fused[0].rrf_score == pytest.approx(2 / 61)
    assert set(fused[0].matched_by) == {"bm25", "vector"}
    assert fused[0].keyword_score == 1.0
    assert fused[0].vector_score == 0.9


@pytest.mark.asyncio
async def test_deterministic_reranker_prefers_lexical_overlap() -> None:
    relevant = build_candidate("美东环境资源调度等待时间长")
    irrelevant = build_candidate("发票抬头填写规则")

    reranked = await DeterministicTestReranker().rerank(
        query="美东资源调度",
        candidates=[irrelevant, relevant],
        top_n=2,
    )

    assert reranked[0].chunk_id == relevant.chunk_id
    assert reranked[0].rerank_rank == 1


def test_context_builder_assigns_citations_and_parent_context() -> None:
    document = KnowledgeDocument(
        id=uuid4(),
        tenant_id="tenant-1",
        source_type="cooper",
        source_id="source-1",
        source_version="v1",
        content_hash="hash",
        title="资源调度说明",
        file_type=".md",
        created_by="tester",
    )
    parent = KnowledgeChunk(
        id=uuid4(),
        tenant_id="tenant-1",
        document_id=document.id,
        chunk_level="parent",
        chunk_index=0,
        content="Parent 完整章节",
        content_hash="parent",
        section_path=["资源调度"],
        token_count=10,
        strategy="parent_child",
    )
    child = KnowledgeChunk(
        id=uuid4(),
        tenant_id="tenant-1",
        document_id=document.id,
        parent_chunk_id=parent.id,
        chunk_level="child",
        chunk_index=0,
        content="Child 召回内容",
        content_hash="child",
        section_path=["资源调度"],
        token_count=5,
        strategy="parent_child",
    )
    candidate = Candidate(
        chunk_id=child.id,
        document_id=document.id,
        content=child.content,
        rerank_score=0.9,
    )

    built = ContextBuilder().build(
        selected=[
            SelectedEvidence(
                child=child,
                parent=parent,
                document=document,
                candidate=candidate,
            )
        ],
        max_tokens=500,
    )

    assert "[资料 1]" in built.context
    assert "Parent 完整章节" in built.context
    assert built.sources[0].citation_id == "资料 1"
