"""在离线评估中执行一次真实检索、回答和引用校验。"""

from typing import Protocol

from app.ab_expert.agent.answer import (
    AnswerGenerator,
    CitationValidator,
)
from app.ab_expert.evaluation.schemas import (
    EvaluationOutput,
    EvaluationStrategy,
    GoldenCase,
)
from app.ab_expert.retrieval.schemas import (
    RequestContext,
    RetrievalResponse,
    SearchFilters,
)
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.core.config import settings


class CaseExecutor(Protocol):
    """评估 Runner 依赖的 Case 执行协议。"""

    async def execute(
        self,
        *,
        case: GoldenCase,
        strategy: EvaluationStrategy,
        run_id: str,
    ) -> EvaluationOutput:
        """执行一条 Case。"""


class KnowledgeCaseExecutor:
    """使用当前 KnowledgeRetrievalService 和 Answer Generator 执行评估。"""

    def __init__(
        self,
        *,
        retrieval_service: KnowledgeRetrievalService,
        answer_generator: AnswerGenerator,
        citation_validator: CitationValidator | None = None,
    ):
        self.retrieval_service = retrieval_service
        self.answer_generator = answer_generator
        self.citation_validator = citation_validator or CitationValidator()

    async def execute(
        self,
        *,
        case: GoldenCase,
        strategy: EvaluationStrategy,
        run_id: str,
    ) -> EvaluationOutput:
        """执行检索、回答和引用校验，不发送 DChat，也不写用户历史。"""
        context = RequestContext(
            tenant_id=settings.ab_expert_tenant_id,
            user_id=f"eval-{case.case_key}",
            username="evaluation.runner",
            roles=tuple(case.roles),
            groups=tuple(case.groups),
            trace_id=f"eval:{run_id}:{case.case_key}",
        )
        retrieval = await self.retrieval_service.retrieve(
            question=case.question,
            context=context,
            filters=_search_filters(case.metadata_filter),
            options=strategy.retrieval_options(),
        )
        if retrieval.fallback_reason or not retrieval.evidence:
            return EvaluationOutput(
                answer="当前无法从可访问资料中确认，请转值班处理。",
                answer_status="transferred",
                retrieval=retrieval,
                citation_valid=True,
            )

        try:
            draft = await self.answer_generator.generate(
                question=case.question,
                retrieval=retrieval,
            )
        except Exception:
            return EvaluationOutput(
                answer="回答模型执行失败，请转值班处理。",
                answer_status="transferred",
                retrieval=retrieval,
                citation_valid=False,
            )

        validated = self.citation_validator.validate(
            answer=draft,
            evidence=retrieval.evidence,
        )
        return EvaluationOutput(
            answer=validated.answer,
            answer_status=(
                "answered"
                if validated.valid and validated.status == "answered"
                else "transferred"
            ),
            retrieval=retrieval,
            citation_valid=validated.valid,
        )


def _search_filters(metadata_filter: dict) -> SearchFilters:
    """只接受 SearchFilters 白名单字段，未知字段不能绕过 ACL。"""
    allowed = {"source_ids", "doc_types", "directory_ids"}
    return SearchFilters(
        **{
            key: value
            for key, value in metadata_filter.items()
            if key in allowed
        }
    )


def empty_retrieval_response(question: str) -> RetrievalResponse:
    """执行器异常时生成可审计的空结果，而不是丢弃该 Case。"""
    return RetrievalResponse(
        original_query=question,
        rewritten_query=question,
        evidence=[],
        context="",
        sources=[],
        fallback_reason="evaluation_executor_failed",
        embedding_profile=settings.embedding_profile,
    )
