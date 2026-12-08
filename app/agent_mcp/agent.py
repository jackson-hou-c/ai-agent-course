from app.agent_mcp.approval import mcp_approval_store
from app.agent_mcp.context_builder import AgentMCPContextBuilder
from app.agent_mcp.mcp_client import LocalEnterpriseMCPClient
from app.agent_mcp.schemas import (
    AgentMCPRunRequest,
    AgentMCPRunResult,
    AgentMCPStatus,
    MCPToolExecutionResult,
)
from app.agent_mcp.tool_router import AgentMCPToolRouter


class AgentWithMCP:
    def __init__(self):
        self.client = LocalEnterpriseMCPClient()
        self.router = AgentMCPToolRouter()
        self.context_builder = AgentMCPContextBuilder()

    def run(
        self,
        request: AgentMCPRunRequest,
    ) -> AgentMCPRunResult:
        trace: list[str] = []

        trace.append(
            f"收到用户请求：{request.user_request}"
        )

        tools = self.client.list_tools(
            role=request.role
        )

        trace.append(
            f"通过 MCP Client 发现工具数量：{len(tools)}"
        )

        selection = self.router.route(
            user_request=request.user_request,
            tools=tools,
        )

        trace.append(
            f"工具路由结果：intent={selection.intent.value}, tool={selection.tool_name}"
        )

        if not selection.tool_name:
            final_answer = self.context_builder.build_answer(
                user_request=request.user_request,
                selection=selection,
                tool_result=None,
            )

            return AgentMCPRunResult(
                status=AgentMCPStatus.NO_TOOL_NEEDED,
                user_request=request.user_request,
                intent=selection.intent,
                selected_tool=selection,
                tool_result=None,
                final_answer=final_answer,
                approval_request=None,
                context=None,
                trace=trace,
            )

        discovered_tool = self._find_tool(
            tools=tools,
            tool_name=selection.tool_name,
        )

        if discovered_tool and discovered_tool.risk_level == "high":
            if not request.confirmed_approval_id:
                approval = mcp_approval_store.create_approval(
                    user_id=request.user_id,
                    tenant_id=request.tenant_id,
                    tool_name=selection.tool_name,
                    arguments=selection.arguments,
                    reason=selection.reason,
                    risk_level=discovered_tool.risk_level,
                )

                trace.append(
                    f"高风险工具需要人工确认：{approval.approval_id}"
                )

                return AgentMCPRunResult(
                    status=AgentMCPStatus.WAITING_APPROVAL,
                    user_request=request.user_request,
                    intent=selection.intent,
                    selected_tool=selection,
                    tool_result=None,
                    final_answer=(
                        "这个操作属于高风险 MCP 工具调用，需要人工确认后才能执行。"
                    ),
                    approval_request=approval,
                    context=None,
                    trace=trace,
                )

            approval = mcp_approval_store.approve(
                request.confirmed_approval_id
            )

            if approval.tool_name != selection.tool_name:
                raise ValueError(
                    "确认的 approval 与当前工具不匹配。"
                )

            trace.append(
                f"已确认高风险工具：{approval.approval_id}"
            )

        tool_result = self.client.call_tool(
            tool_name=selection.tool_name,
            arguments=selection.arguments,
            role=request.role,
            user_id=request.user_id,
            tenant_id=request.tenant_id,
            confirmed=bool(request.confirmed_approval_id),
        )

        trace.append(
            f"MCP 工具调用完成：success={tool_result.success}"
        )

        context = self.context_builder.build_context(
            user_request=request.user_request,
            selection=selection,
            tool_result=tool_result,
        )

        final_answer = self.context_builder.build_answer(
            user_request=request.user_request,
            selection=selection,
            tool_result=tool_result,
        )

        return AgentMCPRunResult(
            status=AgentMCPStatus.SUCCESS if tool_result.success else AgentMCPStatus.FAILED,
            user_request=request.user_request,
            intent=selection.intent,
            selected_tool=selection,
            tool_result=tool_result,
            final_answer=final_answer,
            approval_request=None,
            context=context,
            trace=trace,
        )

    def _find_tool(
        self,
        tools,
        tool_name: str,
    ):
        for tool in tools:
            if tool.name == tool_name:
                return tool

        return None