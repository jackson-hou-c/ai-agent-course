"""离线验证 C5 路由、Graph 分支、证据判断和引用校验。"""

from uuid import uuid4

import pytest

from app.ab_expert.agent.answer import (
    AnswerDraft,
    CitationClaim,
    CitationValidator,
    DeterministicAnswerGenerator,
)
from app.ab_expert.graph.builder import GraphDependencies, build_expert_graph
from app.ab_expert.graph.routing import ExpertRoute, route_question
from app.ab_expert.graph.state import create_initial_state
from app.ab_expert.retrieval.schemas import (
    EvidenceItem,
    EvidenceSource,
    RetrievalResponse,
)
from app.ab_expert.schemas.duty import DutyCurrentData, DutyMemberView
from app.ab_expert.schemas.history import HistorySummaryData


class FakeDutyService:
    async def set_duty(self, **kwargs):
        return DutyCurrentData(
            status="ACTIVE",
            duty=DutyMemberView(
                id=uuid4(),
                duty_ldap=kwargs["target_ldap"],
                set_by=kwargs["actor"].username,
                source="self",
                scope="channel",
                channel_id=kwargs["channel_id"],
                created_at="2026-12-12T00:00:00Z",
            ),
        )

    async def resolve_current(self, **kwargs):
        return DutyCurrentData(status="NOT_CONFIGURED", duty=None)


class FakeHistoryService:
    async def summarize(self, **kwargs):
        return HistorySummaryData(
            user_id=kwargs["dc_user_id"],
            summary="历史摘要",
            turn_count=1,
            empty=False,
            start_at=None,
            end_at=None,
        )


class FakeKnowledgeAgent:
    def __init__(self, response: RetrievalResponse):
        self.response = response

    async def retrieve(self, **kwargs):
        return self.response


class BadCitationAnswerGenerator:
    async def generate(self, **kwargs):
        return AnswerDraft(
            status="answered",
            answer="这是一个没有真实引用的回答。",
            citations=[
                CitationClaim(citation_id="资料 99", claim="不存在")
            ],
        )


class AbstainingAnswerGenerator:
    """模拟 LLM 判断资料不足并返回合法的 abstained 结构化答案。"""

    async def generate(self, **kwargs):
        return AnswerDraft(
            status="abstained",
            answer="当前资料无法确认实时状态，需要转值班处理。",
        )


class FailingKnowledgeAgent:
    async def retrieve(self, **kwargs):
        raise TimeoutError("knowledge agent timeout")


class FailingAnswerGenerator:
    async def generate(self, **kwargs):
        raise TimeoutError("answer model timeout")


def evidence_response(*, citation_id: str = "资料 1") -> RetrievalResponse:
    document_id = uuid4()
    child_id = uuid4()
    source = EvidenceSource(
        citation_id=citation_id,
        chunk_id=child_id,
        document_id=document_id,
        title="资源调度说明",
        heading="排查步骤",
        section_path=["资源调度", "排查步骤"],
        page_from=None,
        page_to=None,
        source_version="v1",
        source_uri="https://cooper.example/doc",
        rerank_score=0.9,
    )
    evidence = EvidenceItem(
        citation_id=citation_id,
        child_chunk_id=child_id,
        parent_chunk_id=uuid4(),
        content="检查资源池容量和调度状态。",
        source=source,
    )
    return RetrievalResponse(
        original_query="问题",
        rewritten_query="问题 排查",
        evidence=[evidence],
        context="[资料 1] 检查资源池容量和调度状态。",
        sources=[source],
        embedding_profile="test_dense_v1",
        reranker_used=True,
    )


def initial_state(question: str):
    return create_initial_state(
        run_id=str(uuid4()),
        trace_id="trace-1",
        tenant_id="tenant-1",
        message_key=f"message-{uuid4().hex}",
        ticket_id=str(uuid4()),
        user_id="user-1",
        username="user.one",
        user_role="user",
        groups=["ab_platform"],
        orgs=[],
        channel_id="channel-1",
        bot_id="bot-1",
        question=question,
    )


def build_graph(response: RetrievalResponse, answer_generator=None):
    return build_expert_graph(
        GraphDependencies(
            duty_service=FakeDutyService(),
            history_service=FakeHistoryService(),
            knowledge_agent=FakeKnowledgeAgent(response),
            answer_generator=answer_generator or DeterministicAnswerGenerator(),
            citation_validator=CitationValidator(),
        )
    )


def test_route_priority_and_duty_target() -> None:
    assert route_question("设置值班为 alice")[0] == ExpertRoute.SET_DUTY
    assert route_question("找值班，转人工")[0] == ExpertRoute.TRANSFER
    assert route_question("我之前问过什么")[0] == ExpertRoute.HISTORY
    assert route_question("空白组为什么没有流量")[0] == ExpertRoute.KNOWLEDGE_QA


@pytest.mark.asyncio
async def test_graph_set_duty_and_history_branches() -> None:
    graph = build_graph(evidence_response())

    duty_result = await graph.ainvoke(initial_state("设置值班为 alice"))
    history_result = await graph.ainvoke(initial_state("我之前问过什么"))

    assert duty_result["route"] == "SET_DUTY"
    assert "alice" in duty_result["final_answer"]
    assert history_result["answer_status"] == "answered"
    assert history_result["final_answer"] == "历史摘要"


@pytest.mark.asyncio
async def test_graph_knowledge_answer_with_valid_citation() -> None:
    graph = build_graph(evidence_response())
    result = await graph.ainvoke(initial_state("资源调度怎么排查"))

    assert result["evidence_status"] == "SUFFICIENT"
    assert result["citation_valid"] is True
    assert result["answer_status"] == "answered"
    assert "资源池容量" in result["final_answer"]


@pytest.mark.asyncio
async def test_graph_insufficient_evidence_transfers_to_duty() -> None:
    graph = build_graph(
        RetrievalResponse(
            original_query="问题",
            rewritten_query="问题",
            evidence=[],
            context="",
            sources=[],
            fallback_reason="no_retrieval_results",
            embedding_profile="test_dense_v1",
        )
    )
    result = await graph.ainvoke(initial_state("资源调度怎么排查"))

    assert result["evidence_status"] == "INSUFFICIENT"
    assert result["answer_status"] == "transferred"
    assert "尚未配置值班人" in result["final_answer"]


@pytest.mark.asyncio
async def test_explicit_transfer_and_invalid_citation_transfer_to_duty() -> None:
    graph = build_graph(evidence_response())
    transfer_result = await graph.ainvoke(initial_state("请转人工"))

    invalid_citation_graph = build_graph(
        evidence_response(),
        answer_generator=BadCitationAnswerGenerator(),
    )
    invalid_result = await invalid_citation_graph.ainvoke(
        initial_state("资源调度怎么排查")
    )

    assert transfer_result["route"] == "TRANSFER"
    assert transfer_result["answer_status"] == "transferred"
    assert invalid_result["citation_valid"] is False
    assert invalid_result["answer_status"] == "transferred"


@pytest.mark.asyncio
async def test_agent_and_answer_failures_fall_back_to_duty() -> None:
    """知识 Agent 或 Answer LLM 失败时应转值班，而不是返回确定答案。"""
    agent_failure_graph = build_expert_graph(
        GraphDependencies(
            duty_service=FakeDutyService(),
            history_service=FakeHistoryService(),
            knowledge_agent=FailingKnowledgeAgent(),
            answer_generator=DeterministicAnswerGenerator(),
            citation_validator=CitationValidator(),
        )
    )
    answer_failure_graph = build_graph(
        evidence_response(),
        answer_generator=FailingAnswerGenerator(),
    )

    agent_result = await agent_failure_graph.ainvoke(
        initial_state("资源调度怎么排查")
    )
    answer_result = await answer_failure_graph.ainvoke(
        initial_state("资源调度怎么排查")
    )

    assert agent_result["retrieval"]["fallback_reason"] == "knowledge_agent_failed"
    assert agent_result["answer_status"] == "transferred"
    assert answer_result["citation_valid"] is False
    assert answer_result["answer_status"] == "transferred"


@pytest.mark.asyncio
async def test_valid_abstained_answer_routes_to_duty() -> None:
    """合法 abstained 不能当成成功回答，必须进入 query_duty。"""
    graph = build_graph(
        evidence_response(),
        answer_generator=AbstainingAnswerGenerator(),
    )

    result = await graph.ainvoke(
        initial_state("美东资源池现在还剩多少槽位？")
    )

    assert result["citation_valid"] is True
    assert result["route"] == "TRANSFER"
    assert result["answer_status"] == "transferred"
    assert "尚未配置值班人" in result["final_answer"]
