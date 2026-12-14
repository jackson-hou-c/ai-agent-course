"""DChat Webhook 快速 ACK API。"""

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.schemas.dchat import (
    DchatAcceptedData,
    DchatWebhookRequest,
)
from app.ab_expert.services.inbound_service import (
    CeleryInboundPublisher,
    InboundAcceptanceService,
    InboundPublisher,
)
from app.core.config import settings
from app.core.request_context import get_trace_id
from app.dependencies.database import get_db_session
from app.schemas.response import ApiResponse

router = APIRouter()


def webhook_token_matches(
    provided_token: str | None,
    expected_token: str,
) -> bool:
    """使用 UTF-8 字节做常量时间比较。

    ``secrets.compare_digest()`` 直接比较 Python ``str`` 时要求内容全部为
    ASCII。Webhook Token 可能由中文、全角符号或其他 Unicode 字符组成，
    因此必须先编码成 bytes，否则鉴权阶段会抛出 TypeError，而不是正常返回
    401/403。
    """
    if not provided_token or not expected_token:
        return False
    return secrets.compare_digest(
        provided_token.encode("utf-8"),
        expected_token.encode("utf-8"),
    )


def get_inbound_publisher() -> InboundPublisher:
    """允许测试覆盖 Celery Publisher，同时生产默认投递 Celery。"""
    return CeleryInboundPublisher()


@router.post(
    "/ab-expert/dchat/webhook",
    response_model=ApiResponse[DchatAcceptedData],
    summary="DChat Webhook 快速受理",
)
async def dchat_webhook(
    request: DchatWebhookRequest,
    session: AsyncSession = Depends(get_db_session),
    publisher: InboundPublisher = Depends(get_inbound_publisher),
    x_webhook_token: str | None = Header(default=None),
) -> ApiResponse[DchatAcceptedData]:
    """完成鉴权、幂等和任务投递后立即 ACK。

    ACK 不代表 Agent 或 LLM 已完成，只代表消息已经可靠登记并进入异步处理。
    """
    if not webhook_token_matches(
        x_webhook_token,
        settings.dchat_webhook_token,
    ):
        raise HTTPException(status_code=403, detail="Webhook Token 不正确")

    service = InboundAcceptanceService(
        session,
        publisher,
    )
    data = await service.accept(
        payload=request,
        trace_id=get_trace_id(),
    )
    return ApiResponse[DchatAcceptedData](data=data)
