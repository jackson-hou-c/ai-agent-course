from dataclasses import asdict

from app.agent_mcp.agent import AgentWithMCP
from app.agent_mcp.approval import mcp_approval_store
from app.agent_mcp.mcp_client import LocalEnterpriseMCPClient
from app.agent_mcp.schemas import AgentMCPRunRequest


class AgentMCPService:
    def __init__(self):
        self.agent = AgentWithMCP()
        self.client = LocalEnterpriseMCPClient()

    def list_tools(
        self,
        role: str = "customer_service",
    ) -> list[dict]:
        return [
            asdict(tool)
            for tool in self.client.list_tools(role)
        ]

    def run(
        self,
        user_request: str,
        user_id: str = "anonymous",
        tenant_id: str = "tenant_001",
        role: str = "customer_service",
        confirmed_approval_id: str | None = None,
    ) -> dict:
        result = self.agent.run(
            AgentMCPRunRequest(
                user_request=user_request,
                user_id=user_id,
                tenant_id=tenant_id,
                role=role,
                confirmed_approval_id=confirmed_approval_id,
            )
        )

        return asdict(result)

    def approve(
        self,
        approval_id: str,
    ) -> dict:
        approval = mcp_approval_store.approve(
            approval_id
        )

        return asdict(approval)

    def reject(
        self,
        approval_id: str,
    ) -> dict:
        approval = mcp_approval_store.reject(
            approval_id
        )

        return asdict(approval)

    def list_approvals(self) -> list[dict]:
        return [
            asdict(item)
            for item in mcp_approval_store.list_all()
        ]

    def read_resource(
        self,
        uri: str,
        role: str = "customer_service",
    ) -> dict:
        return self.client.read_resource(
            uri=uri,
            role=role,
        )

    def render_prompt(
        self,
        name: str,
        arguments: dict,
    ) -> str:
        return self.client.render_prompt(
            name=name,
            arguments=arguments,
        )


agent_mcp_service = AgentMCPService()