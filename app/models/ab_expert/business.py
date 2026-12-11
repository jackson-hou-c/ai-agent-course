"""消息、工单、问答历史、值班、反馈和 Outbox 的 ORM 模型。"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.ab_expert.common import (
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class WebhookEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "webhook_event"

    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        default=uuid4,
        nullable=False,
        unique=True,
    )
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    message_key: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
    )
    message_unique_id: Mapped[str | None] = mapped_column(String(255))
    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="dc.inbound",
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="received",
        index=True,
    )


class InboundTicket(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "inbound_ticket"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    ticket_kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="inbound",
    )
    message_key: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
    )
    dc_user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    bot_id: Mapped[str] = mapped_column(String(255), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(64))
    route: Mapped[str | None] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="received",
        index=True,
    )
    work_node: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="received",
    )
    dchat_stream_id: Mapped[str | None] = mapped_column(String(255))
    answer_md: Mapped[str | None] = mapped_column(Text)
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    qa_turns: Mapped[list["QATurn"]] = relationship(back_populates="inbound_ticket")
    feedbacks: Mapped[list["Feedback"]] = relationship(back_populates="ticket")


class QAProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "qa_profile"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "dc_user_id",
            name="uq_qa_profile_tenant_user",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    dc_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    last_channel_id: Mapped[str | None] = mapped_column(String(255))
    qa_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    turns: Mapped[list["QATurn"]] = relationship(back_populates="profile")


class QATurn(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "qa_turn"
    __table_args__ = (
        UniqueConstraint("tenant_id", "message_key", name="uq_qa_turn_message_key"),
        Index("ix_qa_turn_profile_created", "profile_id", "created_at"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    message_key: Mapped[str] = mapped_column(String(255), nullable=False)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("qa_profile.id", ondelete="RESTRICT"),
        nullable=False,
    )
    inbound_ticket_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inbound_ticket.id", ondelete="RESTRICT"),
        nullable=False,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    answer_type: Mapped[str] = mapped_column(String(16), nullable=False)
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    profile: Mapped[QAProfile] = relationship(back_populates="turns")
    inbound_ticket: Mapped[InboundTicket] = relationship(back_populates="qa_turns")


class DutyMember(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "duty_member"

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    channel_id: Mapped[str | None] = mapped_column(String(255))
    duty_ldap: Mapped[str] = mapped_column(String(255), nullable=False)
    set_by: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


Index(
    "uq_duty_active_scope",
    DutyMember.tenant_id,
    func.coalesce(DutyMember.channel_id, text("'__GLOBAL__'")),
    unique=True,
    postgresql_where=text("active = TRUE"),
)
Index(
    "ix_duty_member_tenant_channel_active",
    DutyMember.tenant_id,
    DutyMember.channel_id,
    DutyMember.active,
)


class Feedback(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "feedback"
    __table_args__ = (
        UniqueConstraint(
            "ticket_id",
            "feedback_seq",
            name="uq_feedback_ticket_seq",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    ticket_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inbound_ticket.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    feedback_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="asked",
        index=True,
    )
    asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action: Mapped[str | None] = mapped_column(String(64))
    callback_nonce: Mapped[str | None] = mapped_column(String(255), unique=True)

    ticket: Mapped[InboundTicket] = relationship(back_populates="feedbacks")


class OutboxEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "outbox_event"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_outbox_idempotency_key"),
        Index("ix_outbox_status_retry", "status", "next_retry_at"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending",
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
