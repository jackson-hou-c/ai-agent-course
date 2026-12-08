from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.agent_mcp.service import agent_mcp_service
from app.schemas.response import ApiResponse


router = APIRouter()


class AgentMCPRunApiRequest(BaseModel):
    user_request: str = Field(..., min_length=1)
    user_id: str = Field(default="anonymous")
    tenant_id: str = Field(default="tenant_001")
    role: str = Field(default="customer_service")
    confirmed_approval_id: str | None = None


class AgentMCPPromptRenderApiRequest(BaseModel):
    name: str = Field(..., min_length=1)
    arguments: dict = Field(default_factory=dict)


@router.get(
    "/agent-mcp/tools",
    response_model=ApiResponse[list[dict]],
)
async def list_tools(
    role: str = "customer_service",
) -> ApiResponse[list[dict]]:
    return ApiResponse[list[dict]](
        data=agent_mcp_service.list_tools(role)
    )


@router.post(
    "/agent-mcp/run",
    response_model=ApiResponse[dict],
)
async def run_agent_mcp(
    request: AgentMCPRunApiRequest,
) -> ApiResponse[dict]:
    result = agent_mcp_service.run(
        user_request=request.user_request,
        user_id=request.user_id,
        tenant_id=request.tenant_id,
        role=request.role,
        confirmed_approval_id=request.confirmed_approval_id,
    )

    return ApiResponse[dict](
        data=result
    )


@router.post(
    "/agent-mcp/approvals/{approval_id}/approve",
    response_model=ApiResponse[dict],
)
async def approve(
    approval_id: str,
) -> ApiResponse[dict]:
    return ApiResponse[dict](
        data=agent_mcp_service.approve(approval_id)
    )


@router.post(
    "/agent-mcp/approvals/{approval_id}/reject",
    response_model=ApiResponse[dict],
)
async def reject(
    approval_id: str,
) -> ApiResponse[dict]:
    return ApiResponse[dict](
        data=agent_mcp_service.reject(approval_id)
    )


@router.get(
    "/agent-mcp/approvals",
    response_model=ApiResponse[list[dict]],
)
async def list_approvals() -> ApiResponse[list[dict]]:
    return ApiResponse[list[dict]](
        data=agent_mcp_service.list_approvals()
    )


@router.get(
    "/agent-mcp/resources/read",
    response_model=ApiResponse[dict],
)
async def read_resource(
    uri: str,
    role: str = "customer_service",
) -> ApiResponse[dict]:
    return ApiResponse[dict](
        data=agent_mcp_service.read_resource(
            uri=uri,
            role=role,
        )
    )


@router.post(
    "/agent-mcp/prompts/render",
    response_model=ApiResponse[dict],
)
async def render_prompt(
    request: AgentMCPPromptRenderApiRequest,
) -> ApiResponse[dict]:
    prompt = agent_mcp_service.render_prompt(
        name=request.name,
        arguments=request.arguments,
    )

    return ApiResponse[dict](
        data={
            "name": request.name,
            "prompt": prompt,
        }
    )