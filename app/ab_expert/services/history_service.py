"""只读取 PostgreSQL 的当前用户问答历史与摘要服务。"""

from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.repositories import QaHistoryRepository
from app.ab_expert.schemas.history import (
    HistoryPageData,
    HistorySummaryData,
    HistoryTurnView,
)
from app.core.exceptions import AppException, ErrorCode
from app.models.ab_expert.business import QATurn


class HistorySummarizer(Protocol):
    """历史摘要器协议。

    C2 使用确定性实现；C5 可以替换为 LangChain HistorySummaryChain，
    同时保持 HistoryService 的调用接口不变。
    """

    async def summarize(self, *, question: str, turns: list[QATurn]) -> str:
        """把当前用户的历史轮次压缩成可读摘要。"""


class RuleBasedHistorySummarizer:
    """不依赖 LLM 的确定性历史摘要器。

    该实现用于 C2 验收和无模型环境。它不会把历史内容当成知识事实，
    只复述 PostgreSQL 中已经记录的问题与答复类型。
    """

    async def summarize(self, *, question: str, turns: list[QATurn]) -> str:
        lines = [
            f"针对“{self._truncate(question, 80)}”，"
            f"你在当前工作区共有 {len(turns)} 轮近期提问记录。"
        ]
        for index, turn in enumerate(turns, start=1):
            created_at = turn.created_at.strftime("%Y-%m-%d %H:%M")
            result_type = "自动答复" if turn.answer_type == "A" else "转值班"
            answer_preview = self._truncate(turn.answer or "暂无答复", 120)
            lines.append(
                f"{index}. {created_at}｜问题：{self._truncate(turn.question, 100)}"
                f"｜结果：{result_type}｜答复：{answer_preview}"
            )
        return "\n".join(lines)[:4000]

    def _truncate(self, text: str, max_chars: int) -> str:
        normalized = " ".join(text.split())
        if len(normalized) <= max_chars:
            return normalized
        return normalized[: max_chars - 1] + "…"


class HistoryService:
    """按 dc_user_id 读取并汇总当前用户历史。

    权限边界由服务端鉴权结果提供。HistoryService 不接受调用方传入的
    任意用户 ID，从而避免普通用户读取其他用户的问答历史。
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        summarizer: HistorySummarizer | None = None,
    ):
        self.session = session
        self.repository = QaHistoryRepository(session)
        self.summarizer = summarizer or RuleBasedHistorySummarizer()

    async def list_history(
        self,
        *,
        tenant_id: str,
        dc_user_id: str,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        before_created_at: datetime | None = None,
        limit: int = 20,
    ) -> HistoryPageData:
        """按 created_at 倒序返回历史，并使用多取一条判断 has_more。"""
        self._validate_time_range(start_at=start_at, end_at=end_at)
        profile = await self.repository.get_profile(
            tenant_id=tenant_id,
            dc_user_id=dc_user_id,
        )
        if profile is None:
            return HistoryPageData(
                user_id=dc_user_id,
                items=[],
                turn_count=0,
                has_more=False,
            )

        turns = await self.repository.list_turns(
            tenant_id=tenant_id,
            profile_id=profile.id,
            start_at=start_at,
            end_at=end_at,
            before_created_at=before_created_at,
            limit=limit + 1,
        )
        has_more = len(turns) > limit
        page_turns = turns[:limit]
        next_cursor = page_turns[-1].created_at if has_more and page_turns else None

        return HistoryPageData(
            user_id=dc_user_id,
            items=[self._to_view(turn) for turn in page_turns],
            turn_count=len(page_turns),
            has_more=has_more,
            next_cursor=next_cursor,
        )

    async def summarize(
        self,
        *,
        tenant_id: str,
        dc_user_id: str,
        question: str,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        limit: int = 20,
    ) -> HistorySummaryData:
        """读取当前用户历史并生成摘要。"""
        self._validate_time_range(start_at=start_at, end_at=end_at)
        profile = await self.repository.get_profile(
            tenant_id=tenant_id,
            dc_user_id=dc_user_id,
        )
        if profile is None:
            return HistorySummaryData(
                user_id=dc_user_id,
                summary="暂无历史提问记录。",
                turn_count=0,
                empty=True,
                start_at=start_at,
                end_at=end_at,
            )

        turns = await self.repository.list_turns(
            tenant_id=tenant_id,
            profile_id=profile.id,
            start_at=start_at,
            end_at=end_at,
            limit=limit,
        )
        if not turns:
            return HistorySummaryData(
                user_id=dc_user_id,
                summary="暂无符合条件的历史提问记录。",
                turn_count=0,
                empty=True,
                start_at=start_at,
                end_at=end_at,
            )

        summary = await self.summarizer.summarize(question=question, turns=turns)
        return HistorySummaryData(
            user_id=dc_user_id,
            summary=summary,
            turn_count=len(turns),
            empty=False,
            start_at=start_at,
            end_at=end_at,
        )

    def _validate_time_range(
        self,
        *,
        start_at: datetime | None,
        end_at: datetime | None,
    ) -> None:
        if start_at and end_at and start_at > end_at:
            raise AppException(
                message="start_at 不能晚于 end_at",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
            )

    def _to_view(self, turn: QATurn) -> HistoryTurnView:
        return HistoryTurnView(
            id=turn.id,
            message_key=turn.message_key,
            question=turn.question,
            answer=turn.answer,
            answer_type=turn.answer_type,
            sources=turn.sources_json,
            trace_id=turn.trace_id,
            created_at=turn.created_at,
        )
