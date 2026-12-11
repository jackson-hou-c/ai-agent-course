"""校验 C1 表、索引和 pgvector 是否已在 PostgreSQL 中生效。"""

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_expected_tables_and_vector_extension_exist(db_session) -> None:
    extension = await db_session.scalar(
        text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
    )
    assert extension == "vector"

    table_names = set(
        (
            await db_session.scalars(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    """
                )
            )
        ).all()
    )
    expected_tables = {
        "duty_member",
        "feedback",
        "inbound_ticket",
        "knowledge_chunks",
        "knowledge_document_acls",
        "knowledge_documents",
        "knowledge_embeddings",
        "knowledge_feedbacks",
        "knowledge_ingestion_runs",
        "knowledge_query_logs",
        "outbox_event",
        "qa_profile",
        "qa_turn",
        "rag_eval_cases",
        "rag_eval_datasets",
        "rag_eval_reports",
        "rag_eval_results",
        "rag_eval_runs",
        "webhook_event",
    }
    assert expected_tables <= table_names


@pytest.mark.asyncio
async def test_embedding_column_uses_pgvector(db_session) -> None:
    udt_name = await db_session.scalar(
        text(
            """
            SELECT udt_name
            FROM information_schema.columns
            WHERE table_name = 'knowledge_embeddings'
              AND column_name = 'embedding'
            """
        )
    )
    assert udt_name == "vector"


@pytest.mark.asyncio
async def test_critical_indexes_exist(db_session) -> None:
    index_names = set(
        (
            await db_session.scalars(
                text(
                    """
                    SELECT indexname
                    FROM pg_indexes
                    WHERE schemaname = 'public'
                    """
                )
            )
        ).all()
    )
    assert {
        "uq_duty_active_scope",
        "uq_knowledge_document_latest",
        "ix_knowledge_embeddings_hnsw",
        "uq_qa_profile_tenant_user",
        "uq_qa_turn_message_key",
    } <= index_names
