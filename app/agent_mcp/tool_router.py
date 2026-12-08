from app.agent_mcp.schemas import (
    AgentMCPIntent,
    MCPDiscoveredTool,
    MCPToolSelection,
)


class AgentMCPToolRouter:
    """
    教学版工具路由器。

    生产环境可以替换成：
    1. LLM Structured Output Router
    2. Embedding Similarity Tool Router
    3. Rule + LLM 混合路由
    """

    def route(
        self,
        user_request: str,
        tools: list[MCPDiscoveredTool],
    ) -> MCPToolSelection:
        tool_names = {
            tool.name
            for tool in tools
        }

        if "退款" in user_request and any(word in user_request for word in ["发起", "申请", "帮我退"]):
            return MCPToolSelection(
                intent=AgentMCPIntent.REFUND_ORDER,
                tool_name="refund_order" if "refund_order" in tool_names else None,
                arguments={
                    "order_id": self._extract_order_id(user_request),
                    "reason": "用户申请退款",
                },
                reason="用户请求发起退款，属于写操作。",
                confidence=0.92,
            )

        if "订单" in user_request and any(char.isdigit() for char in user_request):
            return MCPToolSelection(
                intent=AgentMCPIntent.QUERY_ORDER,
                tool_name="query_order_status" if "query_order_status" in tool_names else None,
                arguments={
                    "order_id": self._extract_order_id(user_request),
                },
                reason="用户询问订单状态，需要调用订单查询工具。",
                confidence=0.9,
            )

        if any(word in user_request for word in ["退款", "物流", "售后", "规则", "可以退"]):
            return MCPToolSelection(
                intent=AgentMCPIntent.SEARCH_POLICY,
                tool_name="search_enterprise_policy" if "search_enterprise_policy" in tool_names else None,
                arguments={
                    "query": user_request,
                },
                reason="用户询问规则类问题，需要检索企业政策。",
                confidence=0.88,
            )

        if any(word in user_request for word in ["客户", "手机号", "会员", "VIP"]):
            return MCPToolSelection(
                intent=AgentMCPIntent.QUERY_CUSTOMER,
                tool_name="query_customer_profile" if "query_customer_profile" in tool_names else None,
                arguments={
                    "mobile": self._extract_mobile(user_request),
                },
                reason="用户询问客户信息，需要调用 CRM 工具。",
                confidence=0.86,
            )

        return MCPToolSelection(
            intent=AgentMCPIntent.GENERAL_CHAT,
            tool_name=None,
            arguments={},
            reason="当前问题不需要调用 MCP 工具。",
            confidence=0.6,
        )

    def _extract_order_id(
        self,
        text: str,
    ) -> str:
        digits = "".join(
            char for char in text
            if char.isdigit()
        )

        return digits or "10001"

    def _extract_mobile(
        self,
        text: str,
    ) -> str:
        digits = "".join(
            char for char in text
            if char.isdigit()
        )

        if len(digits) >= 11:
            return digits[:11]

        return "13800000000"