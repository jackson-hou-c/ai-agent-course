"""DChat Webhook 快速受理和异步任务投递。"""

from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.repositories import (
    InboundTicketRepository,
    OutboxRepository,
    WebhookEventRepository,
)
from app.ab_expert.schemas.dchat import (
    DchatAcceptedData,
    DchatWebhookRequest,
)
from app.core.config import settings
from app.core.exceptions import AppException, ErrorCode


class InboundPublisher(Protocol):
    """将已落库 run_id 投递到 Celery 的协议。"""

    def publish(self, run_id: str) -> str:
        """投递任务并返回 Celery task id。"""


class CeleryInboundPublisher:
    """Celery 入站任务发布器。"""

    def publish(self, run_id: str) -> str:
        from app.ab_expert.tasks.inbound_tasks import process_inbound_run

        task = process_inbound_run.delay(run_id=run_id)
        return task.id


class InboundAcceptanceService:
    """在 ACK 前完成鉴权后的可靠登记、幂等和任务投递。"""

    def __init__(self, session: AsyncSession, publisher: InboundPublisher):
        self.session = session
        self.publisher = publisher
        self.webhooks = WebhookEventRepository(session)
        self.tickets = InboundTicketRepository(session)
        self.outbox = OutboxRepository(session)

    async def accept(
        self,
        *,
        payload: DchatWebhookRequest,
        trace_id: str,
    ) -> DchatAcceptedData:
        """保存 Webhook/Ticket/Outbox 后返回 accepted + run_id。"""
        tenant_id = settings.ab_expert_tenant_id

        async with self.session.begin():
            event, event_created = await self.webhooks.register(
                tenant_id=tenant_id,
                message_key=payload.message_key,
                message_unique_id=payload.message_unique_id,
                payload={
                    **payload.model_dump(mode="json"),
                    "trace_id": trace_id,
                },
            )
            ticket, _ticket_created = await self.tickets.create_or_get(
                tenant_id=tenant_id,
                message_key=payload.message_key,
                dc_user_id=payload.user_id,
                username=payload.username,
                channel_id=payload.channel_id,
                bot_id=payload.bot_id,
                question=payload.text,
            )
            if event_created:
                await self.outbox.enqueue(
                    tenant_id=tenant_id,
                    event_type="PROCESS_INBOUND",
                    aggregate_type="webhook_event",
                    aggregate_id=str(event.run_id),
                    idempotency_key=f"PROCESS_INBOUND:{event.run_id}",
                    payload={
                        "run_id": str(event.run_id),
                        "ticket_id": str(ticket.id),
                        "message_key": payload.message_key,
                    },
                )
            run_id = str(event.run_id)

        if event_created:
            try:
                self.publisher.publish(run_id)
            except Exception as exc:
                raise AppException(
                    message="消息已登记，但 Worker 任务投递失败",
                    code=ErrorCode.INTERNAL_ERROR,
                    status_code=503,
                    data={"run_id": run_id},
                ) from exc

        return DchatAcceptedData(
            run_id=run_id,
            message_key=payload.message_key,
            duplicate=not event_created,
        )
