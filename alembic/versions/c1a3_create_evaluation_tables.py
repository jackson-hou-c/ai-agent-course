"""创建 Ragas 数据集、Case、运行、结果和报告表

Revision ID: c1a3evaluation
Revises: c1a2knowledge
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c1a3evaluation"
down_revision: str | Sequence[str] | None = "c1a2knowledge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rag_eval_datasets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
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
            "name",
            "version",
            name="uq_eval_dataset_tenant_name_version",
        ),
    )
    op.create_index(
        "ix_rag_eval_datasets_tenant_id",
        "rag_eval_datasets",
        ["tenant_id"],
    )

    op.create_table(
        "rag_eval_cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("case_key", sa.String(length=128), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("expected_answer", sa.Text(), nullable=True),
        sa.Column(
            "expected_source_ids",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "expected_chunk_ids",
            postgresql.ARRAY(sa.Uuid()),
            nullable=False,
        ),
        sa.Column(
            "required_keywords",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
        ),
        sa.Column("should_abstain", sa.Boolean(), nullable=False),
        sa.Column("should_transfer", sa.Boolean(), nullable=False),
        sa.Column(
            "metadata_filter",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["rag_eval_datasets.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "dataset_id",
            "case_key",
            name="uq_eval_case_dataset_key",
        ),
    )
    op.create_index("ix_rag_eval_cases_tenant_id", "rag_eval_cases", ["tenant_id"])

    op.create_table(
        "rag_eval_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("code_commit", sa.String(length=64), nullable=True),
        sa.Column("embedding_profile", sa.String(length=128), nullable=False),
        sa.Column("reranker_profile", sa.String(length=128), nullable=True),
        sa.Column("llm_model", sa.String(length=255), nullable=True),
        sa.Column("prompt_version", sa.String(length=128), nullable=True),
        sa.Column(
            "retrieval_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "summary",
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
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["rag_eval_datasets.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rag_eval_runs_tenant_id", "rag_eval_runs", ["tenant_id"])

    op.create_table(
        "rag_eval_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("context", sa.Text(), nullable=True),
        sa.Column(
            "sources",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "retrieval_metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "generation_metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("error_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["rag_eval_cases.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["rag_eval_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "case_id",
            name="uq_eval_result_run_case",
        ),
    )
    op.create_index(
        "ix_rag_eval_results_tenant_id",
        "rag_eval_results",
        ["tenant_id"],
    )
    op.create_index("ix_eval_result_run", "rag_eval_results", ["run_id"])

    op.create_table(
        "rag_eval_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "gates",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "report",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["rag_eval_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rag_eval_reports_tenant_id",
        "rag_eval_reports",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_rag_eval_reports_tenant_id", table_name="rag_eval_reports")
    op.drop_table("rag_eval_reports")

    op.drop_index("ix_eval_result_run", table_name="rag_eval_results")
    op.drop_index("ix_rag_eval_results_tenant_id", table_name="rag_eval_results")
    op.drop_table("rag_eval_results")

    op.drop_index("ix_rag_eval_runs_tenant_id", table_name="rag_eval_runs")
    op.drop_table("rag_eval_runs")

    op.drop_index("ix_rag_eval_cases_tenant_id", table_name="rag_eval_cases")
    op.drop_table("rag_eval_cases")

    op.drop_index("ix_rag_eval_datasets_tenant_id", table_name="rag_eval_datasets")
    op.drop_table("rag_eval_datasets")
