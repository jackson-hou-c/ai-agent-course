"""创建 AB实验小专家消息、工单、问答历史、值班和 Outbox 业务表

Revision ID: c1a1business
Revises: dee03fe95450
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c1a1business"
down_revision: str | Sequence[str] | None = "dee03fe95450"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "webhook_event",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("message_key", sa.String(length=255), nullable=False),
        sa.Column("message_unique_id", sa.String(length=255), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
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
        sa.UniqueConstraint("message_key"),
        sa.UniqueConstraint("run_id"),
    )
    op.create_index("ix_webhook_event_tenant_id", "webhook_event", ["tenant_id"])
    op.create_index("ix_webhook_event_status", "webhook_event", ["status"])

    op.create_table(
        "inbound_ticket",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("ticket_kind", sa.String(length=32), nullable=False),
        sa.Column("message_key", sa.String(length=255), nullable=False),
        sa.Column("dc_user_id", sa.String(length=128), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("channel_id", sa.String(length=255), nullable=False),
        sa.Column("bot_id", sa.String(length=255), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(length=64), nullable=True),
        sa.Column("route", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("work_node", sa.String(length=32), nullable=False),
        sa.Column("dchat_stream_id", sa.String(length=255), nullable=True),
        sa.Column("answer_md", sa.Text(), nullable=True),
        sa.Column(
            "sources_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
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
        sa.UniqueConstraint("message_key"),
    )
    op.create_index("ix_inbound_ticket_tenant_id", "inbound_ticket", ["tenant_id"])
    op.create_index("ix_inbound_ticket_dc_user_id", "inbound_ticket", ["dc_user_id"])
    op.create_index("ix_inbound_ticket_channel_id", "inbound_ticket", ["channel_id"])
    op.create_index("ix_inbound_ticket_route", "inbound_ticket", ["route"])
    op.create_index("ix_inbound_ticket_status", "inbound_ticket", ["status"])

    op.create_table(
        "qa_profile",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("dc_user_id", sa.String(length=128), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("last_channel_id", sa.String(length=255), nullable=True),
        sa.Column("qa_seq", sa.Integer(), nullable=False),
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
            "dc_user_id",
            name="uq_qa_profile_tenant_user",
        ),
    )
    op.create_index("ix_qa_profile_tenant_id", "qa_profile", ["tenant_id"])

    op.create_table(
        "qa_turn",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("message_key", sa.String(length=255), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("inbound_ticket_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("answer_type", sa.String(length=16), nullable=False),
        sa.Column(
            "sources_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("trace_id", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["inbound_ticket_id"],
            ["inbound_ticket.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["qa_profile.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "message_key",
            name="uq_qa_turn_message_key",
        ),
    )
    op.create_index("ix_qa_turn_tenant_id", "qa_turn", ["tenant_id"])
    op.create_index("ix_qa_turn_trace_id", "qa_turn", ["trace_id"])
    op.create_index(
        "ix_qa_turn_profile_created",
        "qa_turn",
        ["profile_id", "created_at"],
    )

    op.create_table(
        "duty_member",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("channel_id", sa.String(length=255), nullable=True),
        sa.Column("duty_ldap", sa.String(length=255), nullable=False),
        sa.Column("set_by", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_duty_member_tenant_id", "duty_member", ["tenant_id"])
    op.create_index(
        "ix_duty_member_tenant_channel_active",
        "duty_member",
        ["tenant_id", "channel_id", "active"],
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_duty_active_scope
        ON duty_member (tenant_id, COALESCE(channel_id, '__GLOBAL__'))
        WHERE active = TRUE
        """
    )

    op.create_table(
        "feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("ticket_id", sa.Uuid(), nullable=False),
        sa.Column("feedback_seq", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=True),
        sa.Column("callback_nonce", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["ticket_id"],
            ["inbound_ticket.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("callback_nonce"),
        sa.UniqueConstraint(
            "ticket_id",
            "feedback_seq",
            name="uq_feedback_ticket_seq",
        ),
    )
    op.create_index("ix_feedback_tenant_id", "feedback", ["tenant_id"])
    op.create_index("ix_feedback_ticket_id", "feedback", ["ticket_id"])
    op.create_index("ix_feedback_status", "feedback", ["status"])

    op.create_table(
        "outbox_event",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
            "idempotency_key",
            name="uq_outbox_idempotency_key",
        ),
    )
    op.create_index("ix_outbox_event_tenant_id", "outbox_event", ["tenant_id"])
    op.create_index(
        "ix_outbox_status_retry",
        "outbox_event",
        ["status", "next_retry_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_status_retry", table_name="outbox_event")
    op.drop_index("ix_outbox_event_tenant_id", table_name="outbox_event")
    op.drop_table("outbox_event")

    op.drop_index("ix_feedback_status", table_name="feedback")
    op.drop_index("ix_feedback_ticket_id", table_name="feedback")
    op.drop_index("ix_feedback_tenant_id", table_name="feedback")
    op.drop_table("feedback")

    op.drop_index("ix_duty_member_tenant_channel_active", table_name="duty_member")
    op.drop_index("uq_duty_active_scope", table_name="duty_member")
    op.drop_index("ix_duty_member_tenant_id", table_name="duty_member")
    op.drop_table("duty_member")

    op.drop_index("ix_qa_turn_profile_created", table_name="qa_turn")
    op.drop_index("ix_qa_turn_trace_id", table_name="qa_turn")
    op.drop_index("ix_qa_turn_tenant_id", table_name="qa_turn")
    op.drop_table("qa_turn")

    op.drop_index("ix_qa_profile_tenant_id", table_name="qa_profile")
    op.drop_table("qa_profile")

    op.drop_index("ix_inbound_ticket_status", table_name="inbound_ticket")
    op.drop_index("ix_inbound_ticket_route", table_name="inbound_ticket")
    op.drop_index("ix_inbound_ticket_channel_id", table_name="inbound_ticket")
    op.drop_index("ix_inbound_ticket_dc_user_id", table_name="inbound_ticket")
    op.drop_index("ix_inbound_ticket_tenant_id", table_name="inbound_ticket")
    op.drop_table("inbound_ticket")

    op.drop_index("ix_webhook_event_status", table_name="webhook_event")
    op.drop_index("ix_webhook_event_tenant_id", table_name="webhook_event")
    op.drop_table("webhook_event")
