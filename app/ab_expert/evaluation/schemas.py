"""C6 Golden Dataset、评估策略和逐题输出模型。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.ab_expert.retrieval.schemas import RetrievalOptions, RetrievalResponse


class EvaluationStrategy(StrEnum):
    """C6 固定评估策略。"""

    BM25_ONLY = "bm25_only"
    VECTOR_ONLY = "vector_only"
    HYBRID_RRF = "hybrid_rrf"
    HYBRID_RRF_RERANK = "hybrid_rrf_rerank"

    def retrieval_options(self) -> RetrievalOptions:
        """转换成检索服务可执行的能力开关。"""
        if self is EvaluationStrategy.BM25_ONLY:
            return RetrievalOptions(
                use_query_rewrite=False,
                use_bm25=True,
                use_vector=False,
                use_reranker=False,
            )
        if self is EvaluationStrategy.VECTOR_ONLY:
            return RetrievalOptions(
                use_query_rewrite=False,
                use_bm25=False,
                use_vector=True,
                use_reranker=False,
            )
        if self is EvaluationStrategy.HYBRID_RRF:
            return RetrievalOptions(
                use_query_rewrite=True,
                use_bm25=True,
                use_vector=True,
                use_reranker=False,
            )
        return RetrievalOptions(
            use_query_rewrite=True,
            use_bm25=True,
            use_vector=True,
            use_reranker=True,
        )


class GoldenCase(BaseModel):
    """一条稳定、可回放的评估问题。"""

    case_key: str = Field(..., min_length=1, max_length=128)
    question: str = Field(..., min_length=1)
    reference_answer: str | None = None
    reference_sources: list[str] = Field(default_factory=list)
    reference_chunks: list[UUID] = Field(default_factory=list)
    required_keywords: list[str] = Field(default_factory=list)
    should_abstain: bool = False
    should_transfer: bool = False
    metadata_filter: dict[str, Any] = Field(default_factory=dict)
    groups: list[str] = Field(default_factory=lambda: ["ab_platform"])
    roles: list[str] = Field(default_factory=lambda: ["user"])


class GoldenDataset(BaseModel):
    """带名称和版本的 Golden Dataset。"""

    name: str = Field(..., min_length=1)
    version: str = Field(..., min_length=1)
    description: str = ""
    source: str = "manual"
    sha256: str = ""
    cases: list[GoldenCase] = Field(..., min_length=1)


class EvaluationOutput(BaseModel):
    """执行一次检索和回答后的可评分输出。"""

    answer: str
    answer_status: str
    retrieval: RetrievalResponse
    citation_valid: bool
    acl_violation: bool = False


class EvaluationCaseMetrics(BaseModel):
    """一条 Case 的确定性指标和可选 Ragas 指标。"""

    retrieval: dict[str, float] = Field(default_factory=dict)
    generation: dict[str, float] = Field(default_factory=dict)
    hard_gates: dict[str, bool] = Field(default_factory=dict)
    latency_ms: int = 0
