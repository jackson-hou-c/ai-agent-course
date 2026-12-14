"""DChat Webhook 请求与 ACK 响应模型。"""

from pydantic import BaseModel, Field


class DchatWebhookRequest(BaseModel):
    """DChat 入站消息字段。

    groups/orgs 必须由可信网关从企业身份系统注入，不能由用户文本生成。
    """

    message_key: str = Field(..., min_length=1, max_length=255)
    message_unique_id: str | None = Field(default=None, max_length=255)
    text: str = Field(..., min_length=1, max_length=4000)
    user_id: str = Field(..., min_length=1, max_length=128)
    username: str = Field(..., min_length=1, max_length=255)
    channel_id: str = Field(..., min_length=1, max_length=255)
    bot_id: str = Field(..., min_length=1, max_length=255)
    user_role: str = Field(default="user", max_length=32)
    groups: list[str] = Field(default_factory=list)
    orgs: list[str] = Field(default_factory=list)
    timestamp: int | None = Field(default=None, ge=0)


class DchatAcceptedData(BaseModel):
    """Webhook 快速 ACK 返回。"""

    status: str = "accepted"
    run_id: str
    message_key: str
    duplicate: bool = False
