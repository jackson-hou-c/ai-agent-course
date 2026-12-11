"""在真实 PostgreSQL 中验证 C2 历史、值班和 Outbox 服务。"""

from uuid import uuid4

import pytest

from app.ab_expert.repositories import InboundTicketRepository
from app.ab_expert.schemas.recording import TurnRecordCommand
from app.ab_expert.services.duty_service import DutyActor, DutyService
from app.ab_expert.services.history_service import HistoryService
from app.ab_expert.services.recorder_service import QaRecorderService
from app.core.exceptions import AppException

pytestmark = pytest.mark.integration


async def create_ticket(session, *, tenant_id: str, message_key: str, user_id: str):
    """创建并提交一张测试工单，模拟 Webhook 已受理后的状态。"""
    ticket, _ = await InboundTicketRepository(session).create_or_get(
        tenant_id=tenant_id,
        message_key=message_key,
        dc_user_id=user_id,
        username=f"{user_id}.ldap",
        channel_id="channel-c2",
        bot_id="bot-c2",
        question="美东任务为什么一直等待调度？",
    )
    await session.commit()
    return ticket


async def record_turn(
    session,
    *,
    tenant_id: str,
    user_id: str,
    message_key: str,
):
    """通过 Outbox 完整记录一轮问答。"""
    ticket = await create_ticket(
        session,
        tenant_id=tenant_id,
        message_key=message_key,
        user_id=user_id,
    )
    recorder = QaRecorderService(session)
    event_id = await recorder.enqueue_turn(
        TurnRecordCommand(
            tenant_id=tenant_id,
            message_key=message_key,
            dc_user_id=user_id,
            username=f"{user_id}.ldap",
            channel_id=ticket.channel_id,
            inbound_ticket_id=ticket.id,
            question=ticket.question,
            answer="请检查美东资源池和任务调度队列。",
            answer_type="A",
            sources=[],
            trace_id=f"trace-{uuid4().hex}",
        )
    )
    result = await recorder.process_event(event_id)
    return ticket, event_id, result


@pytest.mark.asyncio
async def test_outbox_records_history_and_is_idempotent(db_session) -> None:
    """重复 enqueue 和 process 不应生成第二条 qa_turn。"""
    tenant_id = f"tenant-{uuid4().hex}"
    user_id = f"user-{uuid4().hex}"
    message_key = f"message-{uuid4().hex}"

    ticket, event_id, first_result = await record_turn(
        db_session,
        tenant_id=tenant_id,
        user_id=user_id,
        message_key=message_key,
    )
    second_event_id = await QaRecorderService(db_session).enqueue_turn(
        TurnRecordCommand(
            tenant_id=tenant_id,
            message_key=message_key,
            dc_user_id=user_id,
            username=f"{user_id}.ldap",
            channel_id="channel-c2",
            inbound_ticket_id=ticket.id,
            question="美东任务为什么一直等待调度？",
            answer="请检查美东资源池和任务调度队列。",
            answer_type="A",
            sources=[],
            trace_id="trace-duplicate",
        )
    )
    second_result = await QaRecorderService(db_session).process_event(
        second_event_id
    )

    history_page = await HistoryService(db_session).list_history(
        tenant_id=tenant_id,
        dc_user_id=user_id,
    )

    assert first_result.status == "done"
    assert second_event_id == event_id
    assert second_result.status == "done"
    assert history_page.turn_count == 1


@pytest.mark.asyncio
async def test_history_isolation_and_summary(db_session) -> None:
    """用户 A 的摘要不能混入用户 B 的 PostgreSQL 历史。"""
    tenant_id = f"tenant-{uuid4().hex}"
    await record_turn(
        db_session,
        tenant_id=tenant_id,
        user_id="user-a",
        message_key=f"message-a-{uuid4().hex}",
    )
    await record_turn(
        db_session,
        tenant_id=tenant_id,
        user_id="user-b",
        message_key=f"message-b-{uuid4().hex}",
    )

    service = HistoryService(db_session)
    user_a_summary = await service.summarize(
        tenant_id=tenant_id,
        dc_user_id="user-a",
        question="总结我的历史",
    )
    user_b_page = await service.list_history(
        tenant_id=tenant_id,
        dc_user_id="user-b",
    )

    assert user_a_summary.turn_count == 1
    assert user_b_page.turn_count == 1
    assert user_b_page.items[0].question == "美东任务为什么一直等待调度？"
    assert "user-b" not in user_a_summary.summary


@pytest.mark.asyncio
async def test_duty_permissions_and_global_fallback(db_session) -> None:
    """普通用户只能设置本人群值班，管理员可设置全局回退。"""
    tenant_id = f"tenant-{uuid4().hex}"
    service = DutyService(db_session)
    normal_actor = DutyActor(
        tenant_id=tenant_id,
        user_id="user-1",
        username="normal.user",
        is_admin=False,
    )
    admin_actor = DutyActor(
        tenant_id=tenant_id,
        user_id="admin-1",
        username="admin.user",
        is_admin=True,
    )

    channel_result = await service.set_duty(
        actor=normal_actor,
        target_ldap="normal.user",
        scope="channel",
        channel_id="channel-duty",
    )
    assert channel_result.duty is not None
    assert channel_result.duty.duty_ldap == "normal.user"

    with pytest.raises(AppException) as other_user_error:
        await service.set_duty(
            actor=normal_actor,
            target_ldap="other.user",
            scope="channel",
            channel_id="channel-duty",
        )
    assert other_user_error.value.status_code == 403

    with pytest.raises(AppException) as global_error:
        await service.set_duty(
            actor=normal_actor,
            target_ldap="normal.user",
            scope="global",
            channel_id=None,
        )
    assert global_error.value.status_code == 403

    await service.set_duty(
        actor=admin_actor,
        target_ldap="global.owner",
        scope="global",
        channel_id=None,
    )
    fallback = await service.resolve_current(
        tenant_id=tenant_id,
        channel_id="another-channel",
    )
    assert fallback.duty is not None
    assert fallback.duty.duty_ldap == "global.owner"
