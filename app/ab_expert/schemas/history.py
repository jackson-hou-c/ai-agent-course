"""当前用户问答历史查询与摘要接口的数据模型。"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class HistoryTurnView(BaseModel):
    """一轮历史问答的对外表示。"""

    id: UUID
    message_key: str
    question: str
    answer: str | None
    answer_type: str
    sources: list[dict[str, Any]]
    trace_id: str
    created_at: datetime


class HistoryPageData(BaseModel):
    """按时间倒序返回的历史分页结果。"""

    user_id: str
    items: list[HistoryTurnView]
    turn_count: int
    has_more: bool
    next_cursor: datetime | None = None


class HistorySummaryRequest(BaseModel):
    """历史摘要请求。

    C2 使用确定性摘要器，因此不依赖 LLM 和外部模型服务。
    后续接入 HistorySummaryChain 时保持请求结构不变。
    """

    question: str = Field(
        default="请总结我最近的历史提问",
        min_length=1,
        max_length=500,
    )
    start_at: datetime | None = None
    end_at: datetime | None = None
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def validate_time_range(self) -> "HistorySummaryRequest":
        if self.start_at and self.end_at and self.start_at > self.end_at:
            raise ValueError("start_at 不能晚于 end_at")
        return self


class HistorySummaryData(BaseModel):
    """历史摘要接口返回结果。"""

    user_id: str
    summary: str
    turn_count: int
    empty: bool
    start_at: datetime | None
    end_at: datetime | None
