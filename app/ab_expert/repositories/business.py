"""Webhook、工单、问答历史、值班和 Outbox 的 PostgreSQL Repository。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.ab_expert.repositories.base import SqlAlchemyRepository
from app.models.ab_expert.business import (
    DutyMember,
    Feedback,
    InboundTicket,
    OutboxEvent,
    QAProfile,
    QATurn,
    WebhookEvent,
)


class WebhookEventRepository(SqlAlchemyRepository):
    async def get_by_message_key(self, message_key: str) -> WebhookEvent | None:
        return await self.session.scalar(
            select(WebhookEvent).where(WebhookEvent.message_key == message_key)
        )

    async def get_by_run_id(self, run_id: UUID) -> WebhookEvent | None:
        return await self.session.scalar(
            select(WebhookEvent).where(WebhookEvent.run_id == run_id)
        )

    async def mark_status(self, *, run_id: UUID, status: str) -> None:
        """更新 Webhook 异步处理状态。"""
        await self.session.execute(
            update(WebhookEvent)
            .where(WebhookEvent.run_id == run_id)
            .values(status=status)
        )

    async def register(
        self,
        *,
        tenant_id: str,
        message_key: str,
        payload: dict[str, Any],
        message_unique_id: str | None = None,
        event_type: str = "dc.inbound",
    ) -> tuple[WebhookEvent, bool]:
        statement = (
            pg_insert(WebhookEvent)
            .values(
                tenant_id=tenant_id,
                message_key=message_key,
                message_unique_id=message_unique_id,
                event_type=event_type,
                payload=payload,
            )
            .on_conflict_do_nothing(index_elements=["message_key"])
            .returning(WebhookEvent.id)
        )
        created_id = await self.session.scalar(statement)

        if created_id is not None:
            event = await self.session.get(WebhookEvent, created_id)
            if event is None:
                raise RuntimeError("webhook_event insert returned a missing row")
            return event, True

        existing = await self.get_by_message_key(message_key)
        if existing is None:
            raise RuntimeError("webhook_event conflict did not resolve to a row")
        return existing, False


class InboundTicketRepository(SqlAlchemyRepository):
    async def get(self, ticket_id: UUID) -> InboundTicket | None:
        return await self.session.get(InboundTicket, ticket_id)

    async def get_by_message_key(self, message_key: str) -> InboundTicket | None:
        return await self.session.scalar(
            select(InboundTicket).where(InboundTicket.message_key == message_key)
        )

    async def create_or_get(
        self,
        *,
        tenant_id: str,
        message_key: str,
        dc_user_id: str,
        username: str,
        channel_id: str,
        bot_id: str,
        question: str,
    ) -> tuple[InboundTicket, bool]:
        statement = (
            pg_insert(InboundTicket)
            .values(
                tenant_id=tenant_id,
                message_key=message_key,
                dc_user_id=dc_user_id,
                username=username,
                channel_id=channel_id,
                bot_id=bot_id,
                question=question,
            )
            .on_conflict_do_nothing(index_elements=["message_key"])
            .returning(InboundTicket.id)
        )
        created_id = await self.session.scalar(statement)

        if created_id is not None:
            ticket = await self.get(created_id)
            if ticket is None:
                raise RuntimeError("inbound_ticket insert returned a missing row")
            return ticket, True

        existing = await self.get_by_message_key(message_key)
        if existing is None:
            raise RuntimeError("inbound_ticket conflict did not resolve to a row")
        return existing, False

    async def prepare_reply(
        self,
        *,
        ticket_id: UUID,
        route: str,
        answer_status: str,
        answer_md: str,
        sources: list[dict[str, Any]],
        dchat_stream_id: str | None,
    ) -> None:
        """在调用外部 DChat 前保存可恢复的回复计划。

        Graph 和 LLM 可能耗时较长，外部发送也可能在任意网络阶段中断。
        因此先把路由、最终答案、来源和已有气泡 ID 写入 PostgreSQL，再执行
        外部发送。Worker 重试时可以直接复用这些数据，避免再次运行 LLM 或
        生成另一份答案。

        `status=sending` 表示答案已经生成但尚未确认投递；`work_node`
        暂时保存 answered、transferred 或 abstained，供重试恢复业务语义。
        """
        await self.session.execute(
            update(InboundTicket)
            .where(InboundTicket.id == ticket_id)
            .values(
                route=route,
                status="sending",
                work_node=answer_status,
                answer_md=answer_md,
                sources_json=sources,
                dchat_stream_id=dchat_stream_id,
                last_activity_at=func.now(),
            )
        )

    async def set_dchat_stream_id(
        self,
        *,
        ticket_id: UUID,
        dchat_stream_id: str,
    ) -> None:
        """在 start 成功、finish 尚未执行时立即持久化 DChat 气泡 ID。

        该更新必须独立提交。否则 Worker 在 start 后崩溃时，重试会重新创建
        一条气泡，造成用户看到多条“正在处理”或重复回复。
        """
        await self.session.execute(
            update(InboundTicket)
            .where(InboundTicket.id == ticket_id)
            .values(
                dchat_stream_id=dchat_stream_id,
                last_activity_at=func.now(),
            )
        )

    async def mark_reply_sent(
        self,
        *,
        ticket_id: UUID,
        answer_status: str,
        dchat_stream_id: str | None,
    ) -> None:
        """只在 DChat 明确成功返回后把工单切换为已投递终态。

        answered 对应 replied；转人工和拒答保留独立终态，便于运营人员区分
        “机器人已回复”“已转值班”和“无法给出确定答案”。
        """
        terminal_status = {
            "answered": "replied",
            "transferred": "transferred",
            "abstained": "abstained",
        }.get(answer_status, answer_status)
        await self.session.execute(
            update(InboundTicket)
            .where(InboundTicket.id == ticket_id)
            .values(
                status=terminal_status,
                work_node=answer_status,
                dchat_stream_id=dchat_stream_id,
                last_activity_at=func.now(),
            )
        )


class QaHistoryRepository(SqlAlchemyRepository):
    async def get_profile(
        self,
        *,
        tenant_id: str,
        dc_user_id: str,
    ) -> QAProfile | None:
        return await self.session.scalar(
            select(QAProfile).where(
                QAProfile.tenant_id == tenant_id,
                QAProfile.dc_user_id == dc_user_id,
            )
        )

    async def get_or_create_profile(
        self,
        *,
        tenant_id: str,
        dc_user_id: str,
        username: str,
        channel_id: str | None = None,
    ) -> QAProfile:
        statement = (
            pg_insert(QAProfile)
            .values(
                tenant_id=tenant_id,
                dc_user_id=dc_user_id,
                username=username,
                last_channel_id=channel_id,
            )
            .on_conflict_do_nothing(
                constraint="uq_qa_profile_tenant_user",
            )
        )
        await self.session.execute(statement)

        profile = await self.get_profile(
            tenant_id=tenant_id,
            dc_user_id=dc_user_id,
        )
        if profile is None:
            raise RuntimeError("qa_profile upsert did not resolve to a row")
        return profile

    async def get_turn_by_message_key(
        self,
        *,
        tenant_id: str,
        message_key: str,
    ) -> QATurn | None:
        return await self.session.scalar(
            select(QATurn).where(
                QATurn.tenant_id == tenant_id,
                QATurn.message_key == message_key,
            )
        )

    async def insert_turn(
        self,
        *,
        tenant_id: str,
        profile_id: UUID,
        inbound_ticket_id: UUID,
        message_key: str,
        question: str,
        answer: str | None,
        answer_type: str,
        sources: list[dict[str, Any]],
        trace_id: str,
        last_channel_id: str | None = None,
    ) -> tuple[QATurn, bool]:
        statement = (
            pg_insert(QATurn)
            .values(
                tenant_id=tenant_id,
                profile_id=profile_id,
                inbound_ticket_id=inbound_ticket_id,
                message_key=message_key,
                question=question,
                answer=answer,
                answer_type=answer_type,
                sources_json=sources,
                trace_id=trace_id,
            )
            .on_conflict_do_nothing(
                constraint="uq_qa_turn_message_key",
            )
            .returning(QATurn.id)
        )
        created_id = await self.session.scalar(statement)

        if created_id is not None:
            await self.session.execute(
                update(QAProfile)
                .where(QAProfile.id == profile_id)
                .values(
                    qa_seq=QAProfile.qa_seq + 1,
                    last_channel_id=last_channel_id,
                    updated_at=func.now(),
                )
            )
            turn = await self.session.get(QATurn, created_id)
            if turn is None:
                raise RuntimeError("qa_turn insert returned a missing row")
            return turn, True

        existing = await self.get_turn_by_message_key(
            tenant_id=tenant_id,
            message_key=message_key,
        )
        if existing is None:
            raise RuntimeError("qa_turn conflict did not resolve to a row")
        return existing, False

    async def list_turns(
        self,
        *,
        tenant_id: str,
        profile_id: UUID,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        before_created_at: datetime | None = None,
        limit: int = 20,
    ) -> list[QATurn]:
        statement = select(QATurn).where(
            QATurn.tenant_id == tenant_id,
            QATurn.profile_id == profile_id,
        )

        if start_at is not None:
            statement = statement.where(QATurn.created_at >= start_at)
        if end_at is not None:
            statement = statement.where(QATurn.created_at <= end_at)
        if before_created_at is not None:
            statement = statement.where(QATurn.created_at < before_created_at)

        statement = statement.order_by(QATurn.created_at.desc()).limit(limit)
        return list((await self.session.scalars(statement)).all())


class DutyRepository(SqlAlchemyRepository):
    async def get_active(
        self,
        *,
        tenant_id: str,
        channel_id: str | None,
    ) -> DutyMember | None:
        statement = select(DutyMember).where(
            DutyMember.tenant_id == tenant_id,
            DutyMember.active.is_(True),
        )
        if channel_id is None:
            statement = statement.where(DutyMember.channel_id.is_(None))
        else:
            statement = statement.where(DutyMember.channel_id == channel_id)
        return await self.session.scalar(statement)

    async def resolve_current(
        self,
        *,
        tenant_id: str,
        channel_id: str,
    ) -> DutyMember | None:
        channel_duty = await self.get_active(
            tenant_id=tenant_id,
            channel_id=channel_id,
        )
        if channel_duty is not None:
            return channel_duty
        return await self.get_active(tenant_id=tenant_id, channel_id=None)

    async def replace_active(
        self,
        *,
        tenant_id: str,
        channel_id: str | None,
        duty_ldap: str,
        set_by: str,
        source: str,
    ) -> DutyMember:
        statement = update(DutyMember).where(
            DutyMember.tenant_id == tenant_id,
            DutyMember.active.is_(True),
        )
        if channel_id is None:
            statement = statement.where(DutyMember.channel_id.is_(None))
        else:
            statement = statement.where(DutyMember.channel_id == channel_id)

        await self.session.execute(statement.values(active=False))

        duty = DutyMember(
            tenant_id=tenant_id,
            channel_id=channel_id,
            duty_ldap=duty_ldap,
            set_by=set_by,
            source=source,
            active=True,
        )
        self.session.add(duty)
        await self.session.flush()
        return duty


class FeedbackRepository(SqlAlchemyRepository):
    async def create(
        self,
        *,
        tenant_id: str,
        ticket_id: UUID,
        status: str,
        asked_at: datetime | None = None,
        answered_at: datetime | None = None,
        action: str | None = None,
        callback_nonce: str | None = None,
        feedback_seq: int = 1,
    ) -> Feedback:
        feedback = Feedback(
            tenant_id=tenant_id,
            ticket_id=ticket_id,
            status=status,
            asked_at=asked_at,
            answered_at=answered_at,
            action=action,
            callback_nonce=callback_nonce,
            feedback_seq=feedback_seq,
        )
        self.session.add(feedback)
        await self.session.flush()
        return feedback


class OutboxRepository(SqlAlchemyRepository):
    async def enqueue(
        self,
        *,
        tenant_id: str,
        event_type: str,
        aggregate_type: str,
        aggregate_id: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> tuple[OutboxEvent, bool]:
        statement = (
            pg_insert(OutboxEvent)
            .values(
                tenant_id=tenant_id,
                event_type=event_type,
                aggregate_type=aggregate_type,
                aggregate_id=aggregate_id,
                idempotency_key=idempotency_key,
                payload=payload,
            )
            .on_conflict_do_nothing(
                constraint="uq_outbox_idempotency_key",
            )
            .returning(OutboxEvent.id)
        )
        created_id = await self.session.scalar(statement)

        if created_id is not None:
            event = await self.session.get(OutboxEvent, created_id)
            if event is None:
                raise RuntimeError("outbox_event insert returned a missing row")
            return event, True

        existing = await self.session.scalar(
            select(OutboxEvent).where(
                OutboxEvent.idempotency_key == idempotency_key
            )
        )
        if existing is None:
            raise RuntimeError("outbox_event conflict did not resolve to a row")
        return existing, False

    async def get(self, event_id: UUID) -> OutboxEvent | None:
        return await self.session.get(OutboxEvent, event_id)

    async def claim(self, event_id: UUID) -> bool:
        """将待处理事件原子切换为 processing，防止多个 Worker 重复消费。"""
        claimed_id = await self.session.scalar(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.status == "pending",
            )
            .values(status="processing")
            .returning(OutboxEvent.id)
        )
        return claimed_id is not None

    async def mark_done(self, event_id: UUID) -> None:
        """把已成功写入业务表的事件标记为完成。"""
        await self.session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(
                status="done",
                error_message=None,
            )
        )

    async def mark_failed(
        self,
        event_id: UUID,
        *,
        error_message: str,
    ) -> None:
        """记录失败次数和脱敏错误，供后续重试任务扫描。"""
        await self.session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(
                status="failed",
                retry_count=OutboxEvent.retry_count + 1,
                error_message=error_message,
            )
        )

    async def mark_done_by_key(self, idempotency_key: str) -> None:
        """按幂等键标记入站处理事件完成。"""
        await self.session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.idempotency_key == idempotency_key)
            .values(status="done", error_message=None)
        )
