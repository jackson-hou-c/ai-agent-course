"""内部 Hybrid Retrieval API。"""

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.retrieval.schemas import (
    KnowledgeSearchRequest,
    RequestContext,
    RetrievalResponse,
)
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.core.config import settings
from app.core.request_context import get_trace_id
from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db_session
from app.schemas.response import ApiResponse
from app.schemas.user import CurrentUser

router = APIRouter()


@router.post(
    "/ab-expert/knowledge/search",
    response_model=ApiResponse[RetrievalResponse],
    summary="执行权限化 Hybrid Retrieval",
)
async def search_knowledge(
    request: KnowledgeSearchRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    x_user_groups: str = Header(default=""),
    x_user_orgs: str = Header(default=""),
) -> ApiResponse[RetrievalResponse]:
    """调用 BM25、pgvector、RRF、Reranker 和 Context Builder。

    `x-user-groups` 和 `x-user-orgs` 必须由可信网关从企业身份系统注入，
    不能让浏览器或 LLM 直接决定用户组。角色来自现有鉴权依赖。
    """
    context = RequestContext(
        tenant_id=settings.ab_expert_tenant_id,
        user_id=current_user.user_id,
        username=current_user.username,
        roles=(current_user.role.value,),
        groups=tuple(_split_header(x_user_groups)),
        orgs=tuple(_split_header(x_user_orgs)),
        trace_id=get_trace_id(),
    )
    service = KnowledgeRetrievalService(session)
    try:
        result = await service.retrieve(
            question=request.question,
            context=context,
            filters=request.filters,
            top_k=request.top_k,
        )
    finally:
        await service.close()
    return ApiResponse[RetrievalResponse](data=result)


def _split_header(value: str) -> list[str]:
    """解析逗号分隔的网关角色或组织 Header。"""
    return [item.strip() for item in value.split(",") if item.strip()]
