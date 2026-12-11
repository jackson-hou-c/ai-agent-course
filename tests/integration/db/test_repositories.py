"""在真实 PostgreSQL 中验证幂等、事务和核心查询行为。"""

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.ab_expert.repositories import (
    ChunkRepository,
    DocumentRepository,
    DutyRepository,
    EmbeddingRepository,
    EvaluationRepository,
    FeedbackRepository,
    InboundTicketRepository,
    IngestionRunRepository,
    KnowledgeQueryLogRepository,
    OutboxRepository,
    QaHistoryRepository,
    WebhookEventRepository,
)
from app.models.ab_expert.business import DutyMember
from app.models.ab_expert.knowledge import KnowledgeChunk, KnowledgeEmbedding

pytestmark = pytest.mark.integration


async def create_ticket(
    session,
    *,
    tenant_id: str,
    message_key: str,
    user_id: str,
):
    repository = InboundTicketRepository(session)
    return await repository.create_or_get(
        tenant_id=tenant_id,
        message_key=message_key,
        dc_user_id=user_id,
        username="test.user",
        channel_id="channel-1",
        bot_id="bot-1",
        question="空白组为什么没有流量？",
    )


@pytest.mark.asyncio
async def test_webhook_and_ticket_registration_are_idempotent(db_session) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    message_key = f"message-{uuid4().hex}"

    webhook_repository = WebhookEventRepository(db_session)
    first_event, first_created = await webhook_repository.register(
        tenant_id=tenant_id,
        message_key=message_key,
        payload={"message_key": message_key},
    )
    second_event, second_created = await webhook_repository.register(
        tenant_id=tenant_id,
        message_key=message_key,
        payload={"message_key": message_key},
    )

    assert first_created is True
    assert second_created is False
    assert first_event.id == second_event.id
    assert first_event.run_id == second_event.run_id

    first_ticket, first_ticket_created = await create_ticket(
        db_session,
        tenant_id=tenant_id,
        message_key=message_key,
        user_id="user-1",
    )
    second_ticket, second_ticket_created = await create_ticket(
        db_session,
        tenant_id=tenant_id,
        message_key=message_key,
        user_id="user-1",
    )

    assert first_ticket_created is True
    assert second_ticket_created is False
    assert first_ticket.id == second_ticket.id


@pytest.mark.asyncio
async def test_qa_history_is_written_to_postgres_idempotently(db_session) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    message_key = f"message-{uuid4().hex}"
    ticket, _ = await create_ticket(
        db_session,
        tenant_id=tenant_id,
        message_key=message_key,
        user_id="user-history",
    )

    repository = QaHistoryRepository(db_session)
    profile = await repository.get_or_create_profile(
        tenant_id=tenant_id,
        dc_user_id="user-history",
        username="history.user",
        channel_id=ticket.channel_id,
    )
    first_turn, first_created = await repository.insert_turn(
        tenant_id=tenant_id,
        profile_id=profile.id,
        inbound_ticket_id=ticket.id,
        message_key=message_key,
        question=ticket.question,
        answer="请检查分流配置。",
        answer_type="A",
        sources=[],
        trace_id="trace-1",
    )
    second_turn, second_created = await repository.insert_turn(
        tenant_id=tenant_id,
        profile_id=profile.id,
        inbound_ticket_id=ticket.id,
        message_key=message_key,
        question=ticket.question,
        answer="重复写入不应新增轮次。",
        answer_type="A",
        sources=[],
        trace_id="trace-1",
    )

    await db_session.refresh(profile)
    turns = await repository.list_turns(
        tenant_id=tenant_id,
        profile_id=profile.id,
    )

    assert first_created is True
    assert second_created is False
    assert first_turn.id == second_turn.id
    assert profile.qa_seq == 1
    assert [turn.id for turn in turns] == [first_turn.id]


@pytest.mark.asyncio
async def test_duty_resolution_prefers_channel_and_replaces_old_assignment(
    db_session,
) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    channel_id = "channel-duty"
    repository = DutyRepository(db_session)

    await repository.replace_active(
        tenant_id=tenant_id,
        channel_id=None,
        duty_ldap="global.owner",
        set_by="admin",
        source="admin",
    )
    channel_duty = await repository.replace_active(
        tenant_id=tenant_id,
        channel_id=channel_id,
        duty_ldap="channel.owner",
        set_by="admin",
        source="admin",
    )
    resolved = await repository.resolve_current(
        tenant_id=tenant_id,
        channel_id=channel_id,
    )

    assert resolved is not None
    assert resolved.id == channel_duty.id
    assert resolved.duty_ldap == "channel.owner"

    replacement = await repository.replace_active(
        tenant_id=tenant_id,
        channel_id=channel_id,
        duty_ldap="new.owner",
        set_by="admin",
        source="admin",
    )
    await db_session.refresh(channel_duty)

    active_count = await db_session.scalar(
        select(func.count())
        .select_from(DutyMember)
        .where(
            DutyMember.tenant_id == tenant_id,
            DutyMember.channel_id == channel_id,
            DutyMember.active.is_(True),
        )
    )

    assert channel_duty.active is False
    assert replacement.active is True
    assert active_count == 1


@pytest.mark.asyncio
async def test_outbox_is_idempotent(db_session) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    repository = OutboxRepository(db_session)

    first, first_created = await repository.enqueue(
        tenant_id=tenant_id,
        event_type="PERSIST_TURN",
        aggregate_type="inbound_ticket",
        aggregate_id="ticket-1",
        idempotency_key="PERSIST_TURN:ticket-1",
        payload={"ticket_id": "ticket-1"},
    )
    second, second_created = await repository.enqueue(
        tenant_id=tenant_id,
        event_type="PERSIST_TURN",
        aggregate_type="inbound_ticket",
        aggregate_id="ticket-1",
        idempotency_key="PERSIST_TURN:ticket-1",
        payload={"ticket_id": "ticket-1"},
    )

    assert first_created is True
    assert second_created is False
    assert first.id == second.id


@pytest.mark.asyncio
async def test_feedback_and_ingestion_run_repositories(db_session) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    message_key = f"message-{uuid4().hex}"
    ticket, _ = await create_ticket(
        db_session,
        tenant_id=tenant_id,
        message_key=message_key,
        user_id="feedback-user",
    )
    feedback = await FeedbackRepository(db_session).create(
        tenant_id=tenant_id,
        ticket_id=ticket.id,
        status="resolved",
        action="resolved",
    )

    document = await DocumentRepository(db_session).create_version(
        tenant_id=tenant_id,
        source_type="cooper",
        source_id=f"source-{uuid4().hex}",
        source_version="v1",
        content_hash="hash",
        title="Ingestion test",
        file_type=".md",
        created_by="tester",
    )
    ingestion_runs = IngestionRunRepository(db_session)
    run = await ingestion_runs.start(
        tenant_id=tenant_id,
        document_id=document.id,
        stage="parse",
    )
    await ingestion_runs.finish(
        run_id=run.id,
        status="completed",
        metrics={"elements": 4},
    )
    await db_session.refresh(run)

    assert feedback.status == "resolved"
    assert run.status == "completed"
    assert run.metrics == {"elements": 4}
    assert run.finished_at is not None


@pytest.mark.asyncio
async def test_document_chunks_embeddings_and_versions(db_session) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    source_id = f"source-{uuid4().hex}"
    documents = DocumentRepository(db_session)

    first_document = await documents.create_version(
        tenant_id=tenant_id,
        source_type="cooper",
        source_id=source_id,
        source_version="v1",
        content_hash="hash-v1",
        title="AB 分流说明",
        file_type=".md",
        created_by="tester",
    )
    await documents.replace_acls(
        tenant_id=tenant_id,
        document_id=first_document.id,
        acls=[("group", "ab_platform", "read")],
    )

    parent = KnowledgeChunk(
        tenant_id=tenant_id,
        document_id=first_document.id,
        chunk_level="parent",
        chunk_index=0,
        content="Parent section",
        content_hash="parent-hash",
        section_path=["配置", "分流"],
        token_count=10,
        strategy="heading",
        metadata_json={},
    )
    chunks = ChunkRepository(db_session)
    await chunks.add_many([parent])
    child = KnowledgeChunk(
        tenant_id=tenant_id,
        document_id=first_document.id,
        parent_chunk_id=parent.id,
        chunk_level="child",
        chunk_index=0,
        content="Child section",
        content_hash="child-hash",
        section_path=["配置", "分流"],
        token_count=6,
        strategy="heading",
        metadata_json={},
    )
    await chunks.add_many([child])

    vector = [0.0] * 1023 + [1.0]
    embeddings = EmbeddingRepository(db_session)
    await embeddings.upsert_many(
        [
            KnowledgeEmbedding(
                tenant_id=tenant_id,
                chunk_id=child.id,
                embedding_profile="bge_m3_dense_v1",
                embedding_model="BAAI/bge-m3",
                model_revision="test",
                vector_dimension=1024,
                embedding=vector,
                normalized=True,
            )
        ]
    )
    await documents.activate_version(
        tenant_id=tenant_id,
        document_id=first_document.id,
    )

    second_document = await documents.create_version(
        tenant_id=tenant_id,
        source_type="cooper",
        source_id=source_id,
        source_version="v2",
        content_hash="hash-v2",
        title="AB 分流说明",
        file_type=".md",
        created_by="tester",
    )
    await documents.activate_version(
        tenant_id=tenant_id,
        document_id=second_document.id,
    )
    await db_session.refresh(first_document)
    await db_session.refresh(second_document)

    latest = await documents.get_latest_by_source(
        tenant_id=tenant_id,
        source_type="cooper",
        source_id=source_id,
    )
    search_results = await embeddings.vector_search(
        tenant_id=tenant_id,
        embedding_profile="bge_m3_dense_v1",
        query_embedding=vector,
        limit=5,
    )

    assert first_document.is_latest is False
    assert second_document.is_latest is True
    assert latest is not None and latest.id == second_document.id
    assert search_results[0][0] == child.id
    assert search_results[0][1] > 0.99


@pytest.mark.asyncio
async def test_query_log_and_evaluation_repository_round_trip(db_session) -> None:
    tenant_id = f"tenant-{uuid4().hex}"
    message_key = f"message-{uuid4().hex}"
    ticket, _ = await create_ticket(
        db_session,
        tenant_id=tenant_id,
        message_key=message_key,
        user_id="query-user",
    )
    query_logs = KnowledgeQueryLogRepository(db_session)
    query_log = await query_logs.create(
        trace_id="trace-query",
        tenant_id=tenant_id,
        user_id="query-user",
        message_key=message_key,
        ticket_id=ticket.id,
        question=ticket.question,
        answer="测试回答",
        answer_status="answered",
    )

    evaluations = EvaluationRepository(db_session)
    dataset = await evaluations.create_dataset(
        tenant_id=tenant_id,
        name="smoke",
        version="v1",
    )
    case = await evaluations.add_case(
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        case_key="case-1",
        question=ticket.question,
    )
    run = await evaluations.create_run(
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        embedding_profile="bge_m3_dense_v1",
    )
    result = await evaluations.add_result(
        tenant_id=tenant_id,
        run_id=run.id,
        case_id=case.id,
        answer="测试回答",
        context="测试上下文",
        sources=[],
        retrieval_metrics={"recall_at_5": 1.0},
        generation_metrics={"faithfulness": 1.0},
    )
    report = await evaluations.add_report(
        tenant_id=tenant_id,
        run_id=run.id,
        status="completed",
        metrics={"recall_at_5": 1.0},
        gates={"passed": True},
        report={"summary": "ok"},
    )

    assert query_log.ticket_id == ticket.id
    assert result.run_id == run.id
    assert report.run_id == run.id
