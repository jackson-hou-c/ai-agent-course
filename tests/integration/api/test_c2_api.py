"""通过 ASGI 调用验证 C2 值班和历史 API 的鉴权与响应。"""

from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.ab_expert.api.duty import router as duty_router
from app.ab_expert.api.history import router as history_router
from app.ab_expert.repositories import InboundTicketRepository
from app.ab_expert.schemas.recording import TurnRecordCommand
from app.ab_expert.services.recorder_service import QaRecorderService
from app.core.config import settings
from app.core.exception_handlers import register_exception_handlers
from app.dependencies.database import get_db_session

pytestmark = pytest.mark.integration


def build_test_app(db_session) -> FastAPI:
    """构造最小 ASGI App，避免测试加载全部课程 Demo 模块。"""
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(duty_router, prefix=settings.api_v1_prefix)
    app.include_router(history_router, prefix=settings.api_v1_prefix)

    async def override_db_session():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db_session
    return app


def auth_headers(
    *,
    user_id: str,
    username: str,
    role: str = "user",
) -> dict[str, str]:
    """生成测试用鉴权头，角色决定值班接口权限。"""
    return {
        "x-api-key": settings.app_api_key,
        "x-user-id": user_id,
        "x-username": username,
        "x-user-role": role,
    }


async def seed_history(db_session, *, tenant_id: str, user_id: str) -> None:
    """通过真实 Outbox 链路为 API 测试写入一轮历史。"""
    ticket, _ = await InboundTicketRepository(db_session).create_or_get(
        tenant_id=tenant_id,
        message_key=f"message-{uuid4().hex}",
        dc_user_id=user_id,
        username=f"{user_id}.ldap",
        channel_id="channel-api",
        bot_id="bot-api",
        question="CUPED 指标为什么没有回填？",
    )
    await db_session.commit()

    recorder = QaRecorderService(db_session)
    event_id = await recorder.enqueue_turn(
        TurnRecordCommand(
            tenant_id=tenant_id,
            message_key=ticket.message_key,
            dc_user_id=user_id,
            username=f"{user_id}.ldap",
            channel_id=ticket.channel_id,
            inbound_ticket_id=ticket.id,
            question=ticket.question,
            answer="请确认指标回填任务状态。",
            answer_type="A",
            sources=[],
            trace_id=f"trace-{uuid4().hex}",
        )
    )
    await recorder.process_event(event_id)


@pytest.mark.asyncio
async def test_duty_api_permission_and_lookup(db_session) -> None:
    """普通用户设置群值班成功，设置全局值班返回 403。"""
    app = build_test_app(db_session)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        set_response = await client.post(
            "/api/v1/ab-expert/duty/set",
            headers=auth_headers(user_id="user-1", username="normal.user"),
            json={
                "target_ldap": "normal.user",
                "scope": "channel",
                "channel_id": "channel-api",
            },
        )
        current_response = await client.get(
            "/api/v1/ab-expert/duty/current",
            headers=auth_headers(user_id="user-2", username="reader.user"),
            params={"channel_id": "channel-api"},
        )
        forbidden_response = await client.post(
            "/api/v1/ab-expert/duty/set",
            headers=auth_headers(user_id="user-1", username="normal.user"),
            json={
                "target_ldap": "normal.user",
                "scope": "global",
            },
        )

    assert set_response.status_code == 200
    assert set_response.json()["data"]["duty"]["duty_ldap"] == "normal.user"
    assert current_response.status_code == 200
    assert current_response.json()["data"]["status"] == "ACTIVE"
    assert forbidden_response.status_code == 403


@pytest.mark.asyncio
async def test_history_api_only_returns_current_user_data(db_session) -> None:
    """History API 使用鉴权用户 ID，不能通过参数读取其他用户历史。"""
    tenant_id = settings.ab_expert_tenant_id
    user_a = f"user-a-{uuid4().hex}"
    user_b = f"user-b-{uuid4().hex}"
    await seed_history(db_session, tenant_id=tenant_id, user_id=user_a)

    app = build_test_app(db_session)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        user_a_response = await client.get(
            "/api/v1/ab-expert/history",
            headers=auth_headers(user_id=user_a, username="user.a"),
        )
        user_b_response = await client.get(
            "/api/v1/ab-expert/history",
            headers=auth_headers(user_id=user_b, username="user.b"),
        )
        summary_response = await client.post(
            "/api/v1/ab-expert/history/summary",
            headers=auth_headers(user_id=user_a, username="user.a"),
            json={"question": "总结我的历史提问"},
        )

    assert user_a_response.status_code == 200
    assert user_a_response.json()["data"]["turn_count"] == 1
    assert user_a_response.json()["data"]["items"][0]["message_key"]
    assert user_b_response.status_code == 200
    assert user_b_response.json()["data"]["turn_count"] == 0
    assert summary_response.status_code == 200
    assert summary_response.json()["data"]["turn_count"] == 1
