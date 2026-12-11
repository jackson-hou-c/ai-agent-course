"""当前值班查询和值班设置接口。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.schemas.duty import DutyCurrentData, SetDutyRequest
from app.ab_expert.services.duty_service import DutyActor, DutyService
from app.core.config import settings
from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db_session
from app.schemas.response import ApiResponse
from app.schemas.user import CurrentUser, UserRole

router = APIRouter()


def build_duty_actor(current_user: CurrentUser) -> DutyActor:
    """把鉴权得到的用户上下文转换为值班服务使用的 Actor。"""
    return DutyActor(
        tenant_id=settings.ab_expert_tenant_id,
        user_id=current_user.user_id,
        username=current_user.username,
        is_admin=current_user.role == UserRole.ADMIN,
    )


@router.get(
    "/ab-expert/duty/current",
    response_model=ApiResponse[DutyCurrentData],
    summary="查询当前值班",
)
async def get_current_duty(
    channel_id: str = Query(..., min_length=1, max_length=255),
    _current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[DutyCurrentData]:
    """查询群值班，不存在时回退到全局值班。"""
    service = DutyService(session)
    data = await service.resolve_current(
        tenant_id=settings.ab_expert_tenant_id,
        channel_id=channel_id,
    )
    return ApiResponse[DutyCurrentData](data=data)


@router.post(
    "/ab-expert/duty/set",
    response_model=ApiResponse[DutyCurrentData],
    summary="设置当前值班",
)
async def set_current_duty(
    request: SetDutyRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[DutyCurrentData]:
    """设置群值班或全局值班。

    普通用户权限和全局值班权限由 DutyService 统一校验，接口层只负责
    构造可信的 Actor 上下文和响应包装。
    """
    service = DutyService(session)
    data = await service.set_duty(
        actor=build_duty_actor(current_user),
        target_ldap=request.target_ldap,
        scope=request.scope,
        channel_id=request.channel_id,
    )
    return ApiResponse[DutyCurrentData](data=data)
