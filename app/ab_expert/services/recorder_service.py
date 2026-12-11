"""通过 Outbox 异步记录问答历史的服务。"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.repositories import (
    OutboxRepository,
    QaHistoryRepository,
)
from app.ab_expert.schemas.recording import TurnRecordCommand
from app.core.exceptions import AppException, ErrorCode


@dataclass(frozen=True)
class RecordedTurnResult:
    """Outbox 处理和 qa_turn 写入的最终结果。"""

    event_id: UUID
    status: str
    profile_id: UUID | None = None
    turn_id: UUID | None = None
    created: bool = False


class QaRecorderService:
    """将回复完成事件可靠写入 qa_profile 和 qa_turn。

    该服务目前由测试或后续 Celery RecorderWorker 调用。它严格只访问
    PostgreSQL，不读取 Melos 或其他外部历史存储。
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.outbox_repository = OutboxRepository(session)
        self.history_repository = QaHistoryRepository(session)

    async def enqueue_turn(self, command: TurnRecordCommand) -> UUID:
        """把一轮已完成问答写入 Outbox，等待 Worker 消费。

        同一 tenant_id 和 message_key 只允许生成一个 Outbox 事件，
        即使 DChat 重复投递也不会重复增加历史轮次。
        """
        async with self.session.begin():
            event, _ = await self.outbox_repository.enqueue(
                tenant_id=command.tenant_id,
                event_type="PERSIST_QA_TURN",
                aggregate_type="inbound_ticket",
                aggregate_id=str(command.inbound_ticket_id),
                idempotency_key=self._build_idempotency_key(command),
                payload=command.model_dump(mode="json"),
            )
            event_id = event.id

        return event_id

    async def process_event(self, event_id: UUID) -> RecordedTurnResult:
        """原子领取并处理一个 Outbox 事件。

        处理分为两个短事务：
        1. 先把事件从 pending 原子切换为 processing；
        2. 再写 qa_profile/qa_turn，并把事件标记为 done。

        第二步失败时会单独记录 failed 状态，避免事件永久停留在 processing。
        """
        async with self.session.begin():
            event = await self.outbox_repository.get(event_id)
            if event is None:
                raise AppException(
                    message="Outbox 事件不存在",
                    code=ErrorCode.NOT_FOUND,
                    status_code=404,
                )

            if event.status in {"done", "failed", "processing"}:
                return RecordedTurnResult(event_id=event_id, status=event.status)

            claimed = await self.outbox_repository.claim(event_id)
            if not claimed:
                return RecordedTurnResult(event_id=event_id, status="processing")

            payload = event.payload

        try:
            command = TurnRecordCommand.model_validate(payload)
            async with self.session.begin():
                profile = await self.history_repository.get_or_create_profile(
                    tenant_id=command.tenant_id,
                    dc_user_id=command.dc_user_id,
                    username=command.username,
                    channel_id=command.channel_id,
                )
                turn, created = await self.history_repository.insert_turn(
                    tenant_id=command.tenant_id,
                    profile_id=profile.id,
                    inbound_ticket_id=command.inbound_ticket_id,
                    message_key=command.message_key,
                    question=command.question,
                    answer=command.answer,
                    answer_type=command.answer_type,
                    sources=command.sources,
                    trace_id=command.trace_id,
                    last_channel_id=command.channel_id,
                )
                await self.outbox_repository.mark_done(event_id)

            return RecordedTurnResult(
                event_id=event_id,
                status="done",
                profile_id=profile.id,
                turn_id=turn.id,
                created=created,
            )
        except Exception as exc:
            await self.session.rollback()
            async with self.session.begin():
                await self.outbox_repository.mark_failed(
                    event_id,
                    error_message=self._safe_error(exc),
                )
            return RecordedTurnResult(event_id=event_id, status="failed")

    def _build_idempotency_key(self, command: TurnRecordCommand) -> str:
        return f"PERSIST_QA_TURN:{command.tenant_id}:{command.message_key}"

    def _safe_error(self, exc: Exception) -> str:
        return str(exc)[:1000]
