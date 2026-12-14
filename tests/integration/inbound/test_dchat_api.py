"""通过 ASGI 验证 C5 Webhook ACK 接口。"""

from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.ab_expert.api.dchat import get_inbound_publisher
from app.ab_expert.api.dchat import router as dchat_router
from app.core.config import settings
from app.core.exception_handlers import register_exception_handlers
from app.dependencies.database import get_db_session

pytestmark = pytest.mark.integration


class FakePublisher:
    def __init__(self):
        self.run_ids: list[str] = []

    def publish(self, run_id: str) -> str:
        self.run_ids.append(run_id)
        return f"task-{run_id}"


@pytest.mark.asyncio
async def test_dchat_webhook_rejects_missing_token(
    db_session,
    monkeypatch,
) -> None:
    """缺失或空 Webhook Token 时不能登记消息。"""
    monkeypatch.setattr(settings, "dchat_webhook_token", "test-webhook-token")
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(dchat_router, prefix=settings.api_v1_prefix)
    publisher = FakePublisher()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_inbound_publisher] = lambda: publisher

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/ab-expert/dchat/webhook",
            json={
                "message_key": f"message-{uuid4().hex}",
                "text": "无 Token 请求",
                "user_id": "user-api",
                "username": "user.api",
                "channel_id": "channel-api",
                "bot_id": "bot-api",
            },
        )

    assert response.status_code == 403
    assert publisher.run_ids == []


@pytest.mark.asyncio
async def test_dchat_webhook_returns_accepted_and_same_run_id(
    db_session,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "dchat_webhook_token", "test-webhook-token")
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(dchat_router, prefix=settings.api_v1_prefix)
    publisher = FakePublisher()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_inbound_publisher] = lambda: publisher

    message_key = f"message-{uuid4().hex}"
    body = {
        "message_key": message_key,
        "message_unique_id": "stream-api",
        "text": "资源调度怎么排查？",
        "user_id": "user-api",
        "username": "user.api",
        "channel_id": "channel-api",
        "bot_id": "bot-api",
        "groups": ["ab_platform"],
    }
    headers = {"x-webhook-token": "test-webhook-token"}
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.post(
            "/api/v1/ab-expert/dchat/webhook",
            headers=headers,
            json=body,
        )
        second = await client.post(
            "/api/v1/ab-expert/dchat/webhook",
            headers=headers,
            json=body,
        )

    assert first.status_code == 200
    assert first.json()["data"]["status"] == "accepted"
    assert first.json()["data"]["duplicate"] is False
    assert second.status_code == 200
    assert second.json()["data"]["duplicate"] is True
    assert first.json()["data"]["run_id"] == second.json()["data"]["run_id"]
    assert publisher.run_ids == [first.json()["data"]["run_id"]]
