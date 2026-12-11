"""问答历史异步记账相关数据模型。"""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class TurnRecordCommand(BaseModel):
    """一次已完成回复的问答记账命令。

    该对象会作为 Outbox Payload 持久化。RecorderWorker 消费事件后再写
    qa_profile 和 qa_turn，避免用户在等待回复时同步执行额外数据库写入。
    """

    tenant_id: str = Field(..., min_length=1, max_length=128)
    message_key: str = Field(..., min_length=1, max_length=255)
    dc_user_id: str = Field(..., min_length=1, max_length=128)
    username: str = Field(..., min_length=1, max_length=255)
    channel_id: str = Field(..., min_length=1, max_length=255)
    inbound_ticket_id: UUID
    question: str = Field(..., min_length=1)
    answer: str | None = None
    answer_type: Literal["A", "B"]
    sources: list[dict[str, Any]] = Field(default_factory=list)
    trace_id: str = Field(..., min_length=1, max_length=128)
