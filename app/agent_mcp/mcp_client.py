from app.agent_mcp.schemas import (
    MCPDiscoveredTool,
    MCPToolExecutionResult,
)
from app.mcp_server_dev.service import mcp_server_dev_service


class LocalEnterpriseMCPClient:
    """
    教学版 MCP Client。

    真实项目里这里会换成：
    1. MCP Python SDK ClientSession
    2. langchain-mcp-adapters
    3. 自研 MCP Gateway Client
    """

    def list_tools(
        self,
        role: str,
    ) -> list[MCPDiscoveredTool]:
        tools = mcp_server_dev_service.list_tools(role)

        return [
            MCPDiscoveredTool(
                name=item["name"],
                description=item["description"],
                risk_level=item["risk_level"],
                read_only=item["read_only"],
                required_roles=item["required_roles"],
            )
            for item in tools
        ]

    def call_tool(
        self,
        tool_name: str,
        arguments: dict,
        role: str,
        user_id: str,
        tenant_id: str,
        confirmed: bool = False,
    ) -> MCPToolExecutionResult:
        result = mcp_server_dev_service.call_tool(
            tool_name=tool_name,
            arguments=arguments,
            role=role,
            user_id=user_id,
            tenant_id=tenant_id,
            confirmed=confirmed,
        )

        return MCPToolExecutionResult(
            tool_name=tool_name,
            success=result["success"],
            result=result.get("result"),
            error_message=result.get("error_message"),
            risk_level=self._get_risk_level(
                tool_name=tool_name,
                role=role,
            ),
            confirmed=confirmed,
        )

    def list_resources(
        self,
        role: str,
    ) -> list[dict]:
        return mcp_server_dev_service.list_resources(role)

    def read_resource(
        self,
        uri: str,
        role: str,
    ) -> dict:
        return mcp_server_dev_service.read_resource(
            uri=uri,
            role=role,
        )

    def list_prompts(self) -> list[dict]:
        return mcp_server_dev_service.list_prompts()

    def render_prompt(
        self,
        name: str,
        arguments: dict,
    ) -> str:
        return mcp_server_dev_service.render_prompt(
            name=name,
            arguments=arguments,
        )

    def _get_risk_level(
        self,
        tool_name: str,
        role: str,
    ) -> str:
        for tool in mcp_server_dev_service.list_tools(role):
            if tool["name"] == tool_name:
                return tool["risk_level"]

        if tool_name == "refund_order":
            return "high"

        return "low"