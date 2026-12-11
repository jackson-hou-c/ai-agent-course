"""当前用户问答历史查询和摘要接口。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.schemas.history import (
    HistoryPageData,
    HistorySummaryData,
    HistorySummaryRequest,
)
from app.ab_expert.services.history_service import HistoryService
from app.core.config import settings
from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db_session
from app.schemas.response import ApiResponse
from app.schemas.user import CurrentUser

router = APIRouter()


@router.get(
    "/ab-expert/history",
    response_model=ApiResponse[HistoryPageData],
    summary="查询当前用户历史提问",
)
async def list_history(
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    before_created_at: datetime | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[HistoryPageData]:
    """只使用鉴权得到的 user_id 读取当前用户历史。

    接口不接收任意 dc_user_id 参数，因此普通用户不能通过修改 Query
    参数读取其他用户的问答记录。
    """
    service = HistoryService(session)
    data = await service.list_history(
        tenant_id=settings.ab_expert_tenant_id,
        dc_user_id=current_user.user_id,
        start_at=start_at,
        end_at=end_at,
        before_created_at=before_created_at,
        limit=limit,
    )
    return ApiResponse[HistoryPageData](data=data)


@router.post(
    "/ab-expert/history/summary",
    response_model=ApiResponse[HistorySummaryData],
    summary="汇总当前用户历史提问",
)
async def summarize_history(
    request: HistorySummaryRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[HistorySummaryData]:
    """基于 PostgreSQL 历史记录生成 C2 确定性摘要。

    C5 接入 HistorySummaryChain 后，只替换 HistorySummarizer 实现，
    不改变本接口的权限边界和响应结构。
    """
    service = HistoryService(session)
    data = await service.summarize(
        tenant_id=settings.ab_expert_tenant_id,
        dc_user_id=current_user.user_id,
        question=request.question,
        start_at=request.start_at,
        end_at=request.end_at,
        limit=request.limit,
    )
    return ApiResponse[HistorySummaryData](data=data)
