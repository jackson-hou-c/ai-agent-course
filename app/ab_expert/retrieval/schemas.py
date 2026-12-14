"""检索上下文、过滤器、候选和最终证据的数据模型。"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class RequestContext:
    """一次知识检索的可信服务端上下文。

    tenant_id、user_id、roles、groups 和 orgs 只能来自服务端鉴权结果，
    不能由 LLM 或用户问题正文修改。
    """

    tenant_id: str
    user_id: str
    username: str
    roles: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    orgs: tuple[str, ...] = ()
    trace_id: str = ""


class SearchFilters(BaseModel):
    """可选业务过滤条件。

    ACL、tenant、latest 和 active 是强制条件，不放在该对象中，避免调用方
    通过请求参数绕过权限。
    """

    source_ids: list[str] = Field(default_factory=list)
    doc_types: list[str] = Field(default_factory=list)
    directory_ids: list[str] = Field(default_factory=list)


class RetrievalOptions(BaseModel):
    """一次检索可切换的能力组合。

    这些开关只用于离线评估和受控实验，不能改变 tenant、ACL、status、
    latest 和 active 等安全条件。
    """

    use_query_rewrite: bool = True
    use_bm25: bool = True
    use_vector: bool = True
    use_reranker: bool = True

    @property
    def mode_name(self) -> str:
        """返回稳定的评估模式名称。"""
        if self.use_bm25 and self.use_vector:
            base = "hybrid"
        elif self.use_bm25:
            base = "bm25"
        elif self.use_vector:
            base = "vector"
        else:
            base = "disabled"
        return f"{base}_rerank" if self.use_reranker else base


class KnowledgeSearchRequest(BaseModel):
    """内部知识检索 API 请求。"""

    question: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=10)
    filters: SearchFilters = Field(default_factory=SearchFilters)


@dataclass
class Candidate:
    """召回阶段的统一候选结构。

    content 在 PostgreSQL 召回后复核时会被数据库中的最新文本覆盖，
    防止 Elasticsearch 索引滞后导致上下文使用旧内容。
    """

    chunk_id: UUID
    document_id: UUID
    content: str
    heading: str | None = None
    section_path: list[str] = field(default_factory=list)
    page_from: int | None = None
    page_to: int | None = None
    parent_chunk_id: UUID | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    keyword_score: float = 0.0
    vector_score: float = 0.0
    keyword_rank: int | None = None
    vector_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    rerank_rank: int | None = None
    matched_by: list[str] = field(default_factory=list)
    rejected_reason: str | None = None


class EvidenceSource(BaseModel):
    """对用户可见的来源引用。"""

    citation_id: str
    chunk_id: UUID
    document_id: UUID
    title: str
    heading: str | None
    section_path: list[str]
    page_from: int | None
    page_to: int | None
    source_version: str
    source_uri: str | None
    rerank_score: float | None


class EvidenceItem(BaseModel):
    """最终进入 Context 的一段证据。"""

    citation_id: str
    child_chunk_id: UUID
    parent_chunk_id: UUID | None
    content: str
    source: EvidenceSource


class RetrievalResponse(BaseModel):
    """一次完整混合检索结果。

    candidate_snapshot 保存召回和过滤过程，后续会写入 Query Log。
    """

    original_query: str
    rewritten_query: str
    evidence: list[EvidenceItem]
    context: str
    sources: list[EvidenceSource]
    fallback_reason: str | None = None
    candidate_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    rejected_candidates: list[dict[str, Any]] = Field(default_factory=list)
    stage_timings: dict[str, float] = Field(default_factory=dict)
    embedding_profile: str
    reranker_used: bool = False
    retrieval_mode: str = "hybrid_rerank"
