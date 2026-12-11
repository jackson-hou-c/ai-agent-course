"""写入 C2 演示数据，便于通过 DBeaver 和 API 手工验收。

该脚本只用于本地开发数据库，会创建：
1. 一张测试进线工单；
2. 一个 Outbox 事件；
3. 一条 qa_profile 和一条 qa_turn；
4. 一条测试群值班。
"""

import asyncio
import json
from uuid import uuid4

from app.ab_expert.repositories import InboundTicketRepository
from app.ab_expert.schemas.recording import TurnRecordCommand
from app.ab_expert.services.duty_service import DutyActor, DutyService
from app.ab_expert.services.recorder_service import QaRecorderService
from app.core.config import settings
from app.db.session import AsyncSessionLocal

DEMO_USER_ID = "c2-demo-user"
DEMO_USERNAME = "c2.demo"
DEMO_CHANNEL_ID = "c2-demo-channel"


async def main() -> None:
    """创建一轮问答历史和群值班，并输出可用于查询的关键标识。"""
    tenant_id = settings.ab_expert_tenant_id
    message_key = f"c2-demo-{uuid4().hex}"

    async with AsyncSessionLocal() as session:
        ticket_repository = InboundTicketRepository(session)
        ticket, _ = await ticket_repository.create_or_get(
            tenant_id=tenant_id,
            message_key=message_key,
            dc_user_id=DEMO_USER_ID,
            username=DEMO_USERNAME,
            channel_id=DEMO_CHANNEL_ID,
            bot_id="c2-demo-bot",
            question="CUPED 指标为什么没有回填？",
        )
        await session.commit()

        recorder = QaRecorderService(session)
        event_id = await recorder.enqueue_turn(
            TurnRecordCommand(
                tenant_id=tenant_id,
                message_key=message_key,
                dc_user_id=DEMO_USER_ID,
                username=DEMO_USERNAME,
                channel_id=DEMO_CHANNEL_ID,
                inbound_ticket_id=ticket.id,
                question=ticket.question,
                answer="请检查指标回填任务状态和实验数据产出时间。",
                answer_type="A",
                sources=[],
                trace_id=f"c2-demo-trace-{uuid4().hex}",
            )
        )
        recorded = await recorder.process_event(event_id)

        duty_service = DutyService(session)
        await duty_service.set_duty(
            actor=DutyActor(
                tenant_id=tenant_id,
                user_id=DEMO_USER_ID,
                username=DEMO_USERNAME,
                is_admin=False,
            ),
            target_ldap=DEMO_USERNAME,
            scope="channel",
            channel_id=DEMO_CHANNEL_ID,
        )

    print(
        json.dumps(
            {
                "tenant_id": tenant_id,
                "user_id": DEMO_USER_ID,
                "username": DEMO_USERNAME,
                "channel_id": DEMO_CHANNEL_ID,
                "message_key": message_key,
                "outbox_event_id": str(event_id),
                "qa_turn_id": str(recorded.turn_id),
                "qa_turn_status": recorded.status,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
