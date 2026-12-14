"""验证 Webhook ACK、LangGraph 执行、DChat 发送和历史落库。"""

from contextlib import contextmanager
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.ab_expert.agent.answer import (
    CitationValidator,
    DeterministicAnswerGenerator,
)
from app.ab_expert.graph.builder import GraphDependencies, build_expert_graph
from app.ab_expert.observability import NoopTraceRecorder, TraceHandle
from app.ab_expert.retrieval.schemas import (
    EvidenceItem,
    EvidenceSource,
    RetrievalResponse,
)
from app.ab_expert.schemas.dchat import DchatWebhookRequest
from app.ab_expert.schemas.duty import DutyCurrentData
from app.ab_expert.schemas.history import HistorySummaryData
from app.ab_expert.services.dchat_service import (
    DchatSendResult,
    FakeDChatClient,
)
from app.ab_expert.services.inbound_processing import InboundProcessingService
from app.ab_expert.services.inbound_service import InboundAcceptanceService
from app.models.ab_expert.business import (
    InboundTicket,
    OutboxEvent,
    QATurn,
    WebhookEvent,
)
from app.models.ab_expert.knowledge import KnowledgeQueryLog

pytestmark = pytest.mark.integration


class FakePublisher:
    def __init__(self):
        self.run_ids: list[str] = []

    def publish(self, run_id: str) -> str:
        self.run_ids.append(run_id)
        return f"task-{run_id}"


class NoDutyService:
    async def resolve_current(self, **kwargs):
        return DutyCurrentData(status="NOT_CONFIGURED", duty=None)


class NoopHistoryService:
    async def summarize(self, **kwargs):
        return HistorySummaryData(
            user_id=kwargs["dc_user_id"],
            summary="暂无历史提问记录。",
            turn_count=0,
            empty=True,
            start_at=None,
            end_at=None,
        )


class FixedKnowledgeAgent:
    def __init__(self):
        self.calls = 0

    async def retrieve(self, **kwargs):
        self.calls += 1
        document_id = uuid4()
        child_id = uuid4()
        source = EvidenceSource(
            citation_id="资料 1",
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
            citation_id="资料 1",
            child_chunk_id=child_id,
            parent_chunk_id=uuid4(),
            content="检查资源池容量和任务调度状态。",
            source=source,
        )
        return RetrievalResponse(
            original_query=kwargs["question"],
            rewritten_query=f"{kwargs['question']} 排查",
            evidence=[evidence],
            context="[资料 1] 检查资源池容量和任务调度状态。",
            sources=[source],
            embedding_profile="test_dense_v1",
            reranker_used=True,
        )


class FailAfterStartDChatClient:
    """第一次在持久化气泡 ID 后模拟进程失败，第二次复用同一气泡。"""

    def __init__(self):
        self.attempts: list[str] = []
        self.sent: list[str] = []

    async def send_reply(
        self,
        *,
        channel_id: str,
        message_key: str,
        text: str,
        message_unique_id: str | None,
        on_stream_started=None,
    ) -> DchatSendResult:
        stream_id = message_unique_id or f"stream-retry-{len(self.attempts) + 1}"
        self.attempts.append(stream_id)
        if on_stream_started is not None:
            await on_stream_started(stream_id)
        if len(self.attempts) == 1:
            raise RuntimeError("模拟 finish 前 Worker 中断")
        self.sent.append(stream_id)
        return DchatSendResult(
            message_unique_id=stream_id,
            success=True,
        )


class FakeTraceRecorder(NoopTraceRecorder):
    """向 Query Log 注入稳定 Langfuse Trace ID，不访问外部平台。"""

    @contextmanager
    def start_trace(
        self,
        *,
        business_trace_id: str,
        run_id: str,
        question: str,
        metadata=None,
        user_id: str | None = None,
        session_id: str | None = None,
        tags: list[str] | None = None,
    ):
        yield TraceHandle(
            langfuse_trace_id=f"lf-{run_id}",
            callbacks=[],
        )


def webhook_payload(message_key: str) -> DchatWebhookRequest:
    return DchatWebhookRequest(
        message_key=message_key,
        message_unique_id="stream-1",
        text="资源调度怎么排查？",
        user_id="user-c5",
        username="user.c5",
        channel_id="channel-c5",
        bot_id="bot-c5",
        groups=["ab_platform"],
    )


@pytest.mark.asyncio
async def test_webhook_ack_is_idempotent(db_session) -> None:
    """重复 message_key 只登记一个 Event/Ticket/Outbox 和一次任务投递。"""
    publisher = FakePublisher()
    service = InboundAcceptanceService(db_session, publisher)
    message_key = f"message-{uuid4().hex}"

    first = await service.accept(
        payload=webhook_payload(message_key),
        trace_id="trace-first",
    )
    second = await service.accept(
        payload=webhook_payload(message_key),
        trace_id="trace-duplicate",
    )

    event_count = await db_session.scalar(
        select(func.count()).select_from(WebhookEvent).where(
            WebhookEvent.message_key == message_key
        )
    )
    ticket_count = await db_session.scalar(
        select(func.count()).select_from(InboundTicket).where(
            InboundTicket.message_key == message_key
        )
    )
    outbox_count = await db_session.scalar(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.aggregate_id == first.run_id
        )
    )

    assert first.run_id == second.run_id
    assert first.duplicate is False
    assert second.duplicate is True
    assert event_count == 1
    assert ticket_count == 1
    assert outbox_count == 1
    assert publisher.run_ids == [first.run_id]


@pytest.mark.asyncio
async def test_inbound_run_executes_graph_sends_and_persists(db_session) -> None:
    """完整验证 ACK 后的 Graph、DChat、Query Log 和 qa_turn。"""
    publisher = FakePublisher()
    message_key = f"message-{uuid4().hex}"
    accepted = await InboundAcceptanceService(
        db_session,
        publisher,
    ).accept(
        payload=webhook_payload(message_key),
        trace_id="trace-run",
    )

    dchat = FakeDChatClient()
    graph = build_expert_graph(
        GraphDependencies(
            duty_service=NoDutyService(),
            history_service=NoopHistoryService(),
            knowledge_agent=FixedKnowledgeAgent(),
            answer_generator=DeterministicAnswerGenerator(),
            citation_validator=CitationValidator(),
        )
    )
    processor = InboundProcessingService(
        db_session,
        graph=graph,
        dchat_client=dchat,
        tracer=FakeTraceRecorder(),
    )
    result = await processor.process_run(accepted.run_id)
    duplicate = await processor.process_run(accepted.run_id)

    event = await db_session.scalar(
        select(WebhookEvent).where(WebhookEvent.message_key == message_key)
    )
    ticket = await db_session.scalar(
        select(InboundTicket).where(InboundTicket.message_key == message_key)
    )
    turn = await db_session.scalar(
        select(QATurn).where(QATurn.message_key == message_key)
    )
    query_log = await db_session.scalar(
        select(KnowledgeQueryLog).where(
            KnowledgeQueryLog.message_key == message_key
        )
    )

    assert result["status"] == "done"
    assert event is not None and event.status == "done"
    assert ticket is not None and ticket.status == "replied"
    assert turn is not None and "资源池容量" in (turn.answer or "")
    assert query_log is not None and query_log.answer_status == "answered"
    assert query_log.langfuse_trace_id == f"lf-{accepted.run_id}"
    assert query_log.prompt_version == "c6-answer-v2"
    assert len(dchat.messages) == 1
    assert dchat.messages[0]["message_unique_id"] == "stream-1"
    assert duplicate["duplicate"] is True


@pytest.mark.asyncio
async def test_inbound_retry_reuses_answer_and_stream_without_rerunning_graph(
    db_session,
) -> None:
    """DChat 中断后的重试必须复用答案和气泡 ID，且只发送一次成功回复。"""
    publisher = FakePublisher()
    message_key = f"message-{uuid4().hex}"
    accepted = await InboundAcceptanceService(
        db_session,
        publisher,
    ).accept(
        payload=webhook_payload(message_key).model_copy(
            update={"message_unique_id": None}
        ),
        trace_id="trace-retry",
    )

    knowledge_agent = FixedKnowledgeAgent()
    graph = build_expert_graph(
        GraphDependencies(
            duty_service=NoDutyService(),
            history_service=NoopHistoryService(),
            knowledge_agent=knowledge_agent,
            answer_generator=DeterministicAnswerGenerator(),
            citation_validator=CitationValidator(),
        )
    )
    dchat = FailAfterStartDChatClient()
    processor = InboundProcessingService(
        db_session,
        graph=graph,
        dchat_client=dchat,
    )

    with pytest.raises(RuntimeError, match="模拟 finish"):
        await processor.process_run(accepted.run_id)

    result = await processor.process_run(accepted.run_id)

    ticket = await db_session.scalar(
        select(InboundTicket).where(InboundTicket.message_key == message_key)
    )
    query_log_count = await db_session.scalar(
        select(func.count())
        .select_from(KnowledgeQueryLog)
        .where(KnowledgeQueryLog.message_key == message_key)
    )
    turn_count = await db_session.scalar(
        select(func.count()).select_from(QATurn).where(
            QATurn.message_key == message_key
        )
    )

    assert knowledge_agent.calls == 1
    assert dchat.attempts == ["stream-retry-1", "stream-retry-1"]
    assert dchat.sent == ["stream-retry-1"]
    assert result["status"] == "done"
    assert ticket is not None
    assert ticket.status == "replied"
    assert ticket.dchat_stream_id == "stream-retry-1"
    assert query_log_count == 1
    assert turn_count == 1
