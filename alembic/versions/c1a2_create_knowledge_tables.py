"""创建知识文档、ACL、Chunk、pgvector、Query Log 和入库任务表

Revision ID: c1a2knowledge
Revises: c1a1business
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c1a2knowledge"
down_revision: str | Sequence[str] | None = "c1a1business"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("source_version", sa.String(length=128), nullable=False),
        sa.Column("source_uri", sa.Text(), nullable=True),
        sa.Column("object_key", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("doc_type", sa.String(length=64), nullable=True),
        sa.Column("directory_id", sa.String(length=255), nullable=True),
        sa.Column("file_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("processing_stage", sa.String(length=32), nullable=False),
        sa.Column("is_latest", sa.Boolean(), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "source_type",
            "source_id",
            "source_version",
            name="uq_knowledge_document_source_version",
        ),
    )
    op.create_index(
        "ix_knowledge_documents_tenant_id",
        "knowledge_documents",
        ["tenant_id"],
    )
    op.create_index(
        "ix_knowledge_documents_source_id",
        "knowledge_documents",
        ["source_id"],
    )
    op.create_index(
        "ix_knowledge_documents_doc_type",
        "knowledge_documents",
        ["doc_type"],
    )
    op.create_index(
        "ix_knowledge_documents_directory_id",
        "knowledge_documents",
        ["directory_id"],
    )
    op.create_index(
        "ix_knowledge_documents_status",
        "knowledge_documents",
        ["status"],
    )
    op.create_index(
        "ix_knowledge_document_active",
        "knowledge_documents",
        ["tenant_id", "status", "is_latest"],
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_knowledge_document_latest
        ON knowledge_documents (tenant_id, source_type, source_id)
        WHERE is_latest = TRUE
        """
    )

    op.create_table(
        "knowledge_document_acls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("principal_type", sa.String(length=32), nullable=False),
        sa.Column("principal_id", sa.String(length=255), nullable=False),
        sa.Column("permission", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["knowledge_documents.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "principal_type",
            "principal_id",
            "permission",
            name="uq_document_acl_principal_permission",
        ),
    )
    op.create_index(
        "ix_knowledge_document_acls_document_id",
        "knowledge_document_acls",
        ["document_id"],
    )
    op.create_index(
        "ix_document_acl_lookup",
        "knowledge_document_acls",
        ["tenant_id", "principal_type", "principal_id", "permission"],
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("parent_chunk_id", sa.Uuid(), nullable=True),
        sa.Column("chunk_level", sa.String(length=16), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column(
            "section_path",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
        ),
        sa.Column("page_from", sa.Integer(), nullable=True),
        sa.Column("page_to", sa.Integer(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("strategy", sa.String(length=64), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["knowledge_documents.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_chunk_id"],
            ["knowledge_chunks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "chunk_level",
            "chunk_index",
            name="uq_knowledge_chunk_document_level_index",
        ),
    )
    op.create_index("ix_knowledge_chunks_tenant_id", "knowledge_chunks", ["tenant_id"])
    op.create_index(
        "ix_knowledge_chunk_document_active",
        "knowledge_chunks",
        ["document_id", "is_active"],
    )

    op.create_table(
        "knowledge_embeddings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_profile", sa.String(length=128), nullable=False),
        sa.Column("embedding_model", sa.String(length=255), nullable=False),
        sa.Column("model_revision", sa.String(length=128), nullable=True),
        sa.Column("vector_dimension", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(dim=1024), nullable=False),
        sa.Column("normalized", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["knowledge_chunks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "chunk_id",
            "embedding_profile",
            name="uq_knowledge_embedding_chunk_profile",
        ),
    )
    op.create_index(
        "ix_knowledge_embeddings_tenant_id",
        "knowledge_embeddings",
        ["tenant_id"],
    )
    op.execute(
        """
        CREATE INDEX ix_knowledge_embeddings_hnsw
        ON knowledge_embeddings
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
        """
    )

    op.create_table(
        "knowledge_query_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trace_id", sa.String(length=128), nullable=False),
        sa.Column("langfuse_trace_id", sa.String(length=128), nullable=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("message_key", sa.String(length=255), nullable=True),
        sa.Column("ticket_id", sa.Uuid(), nullable=True),
        sa.Column("channel_id", sa.String(length=255), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("rewritten_question", sa.Text(), nullable=True),
        sa.Column("intent", sa.String(length=64), nullable=True),
        sa.Column(
            "metadata_filter",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("retrieval_mode", sa.String(length=32), nullable=True),
        sa.Column("candidate_k", sa.Integer(), nullable=True),
        sa.Column("final_k", sa.Integer(), nullable=True),
        sa.Column(
            "candidate_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "selected_chunk_ids",
            postgresql.ARRAY(sa.Uuid()),
            nullable=False,
        ),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("answer_status", sa.String(length=32), nullable=False),
        sa.Column(
            "citations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("fallback_reason", sa.String(length=128), nullable=True),
        sa.Column("model", sa.String(length=255), nullable=True),
        sa.Column("prompt_version", sa.String(length=128), nullable=True),
        sa.Column(
            "stage_timings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("cost", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["ticket_id"],
            ["inbound_ticket.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_query_logs_trace_id",
        "knowledge_query_logs",
        ["trace_id"],
    )
    op.create_index(
        "ix_knowledge_query_logs_langfuse_trace_id",
        "knowledge_query_logs",
        ["langfuse_trace_id"],
    )
    op.create_index(
        "ix_knowledge_query_logs_tenant_id",
        "knowledge_query_logs",
        ["tenant_id"],
    )
    op.create_index(
        "ix_knowledge_query_logs_user_id",
        "knowledge_query_logs",
        ["user_id"],
    )
    op.create_index(
        "ix_knowledge_query_logs_message_key",
        "knowledge_query_logs",
        ["message_key"],
    )

    op.create_table(
        "knowledge_feedbacks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("query_log_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("rating", sa.String(length=32), nullable=True),
        sa.Column("feedback_type", sa.String(length=64), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["query_log_id"],
            ["knowledge_query_logs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_feedbacks_tenant_id",
        "knowledge_feedbacks",
        ["tenant_id"],
    )

    op.create_table(
        "knowledge_ingestion_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["knowledge_documents.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_ingestion_runs_tenant_id",
        "knowledge_ingestion_runs",
        ["tenant_id"],
    )
    op.create_index(
        "ix_ingestion_run_document_stage",
        "knowledge_ingestion_runs",
        ["document_id", "stage"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ingestion_run_document_stage",
        table_name="knowledge_ingestion_runs",
    )
    op.drop_index(
        "ix_knowledge_ingestion_runs_tenant_id",
        table_name="knowledge_ingestion_runs",
    )
    op.drop_table("knowledge_ingestion_runs")

    op.drop_index(
        "ix_knowledge_feedbacks_tenant_id",
        table_name="knowledge_feedbacks",
    )
    op.drop_table("knowledge_feedbacks")

    op.drop_index(
        "ix_knowledge_query_logs_message_key",
        table_name="knowledge_query_logs",
    )
    op.drop_index(
        "ix_knowledge_query_logs_user_id",
        table_name="knowledge_query_logs",
    )
    op.drop_index(
        "ix_knowledge_query_logs_tenant_id",
        table_name="knowledge_query_logs",
    )
    op.drop_index(
        "ix_knowledge_query_logs_langfuse_trace_id",
        table_name="knowledge_query_logs",
    )
    op.drop_index(
        "ix_knowledge_query_logs_trace_id",
        table_name="knowledge_query_logs",
    )
    op.drop_table("knowledge_query_logs")

    op.drop_index(
        "ix_knowledge_embeddings_hnsw",
        table_name="knowledge_embeddings",
    )
    op.drop_index(
        "ix_knowledge_embeddings_tenant_id",
        table_name="knowledge_embeddings",
    )
    op.drop_table("knowledge_embeddings")

    op.drop_index(
        "ix_knowledge_chunk_document_active",
        table_name="knowledge_chunks",
    )
    op.drop_index("ix_knowledge_chunks_tenant_id", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")

    op.drop_index(
        "ix_document_acl_lookup",
        table_name="knowledge_document_acls",
    )
    op.drop_index(
        "ix_knowledge_document_acls_document_id",
        table_name="knowledge_document_acls",
    )
    op.drop_table("knowledge_document_acls")

    op.drop_index(
        "uq_knowledge_document_latest",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_document_active",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_documents_status",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_documents_directory_id",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_documents_doc_type",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_documents_source_id",
        table_name="knowledge_documents",
    )
    op.drop_index(
        "ix_knowledge_documents_tenant_id",
        table_name="knowledge_documents",
    )
    op.drop_table("knowledge_documents")
