from app.agent_mcp.schemas import (
    MCPToolExecutionResult,
    MCPToolSelection,
)


class AgentMCPContextBuilder:
    def build_context(
        self,
        user_request: str,
        selection: MCPToolSelection,
        tool_result: MCPToolExecutionResult | None,
    ) -> str:
        lines = [
            "# Agent MCP Context",
            "",
            f"用户请求：{user_request}",
            "",
            "## 工具选择",
            f"- intent：{selection.intent.value}",
            f"- tool_name：{selection.tool_name}",
            f"- reason：{selection.reason}",
            f"- confidence：{selection.confidence}",
        ]

        if tool_result:
            lines.extend([
                "",
                "## 工具执行结果",
                f"- tool_name：{tool_result.tool_name}",
                f"- success：{tool_result.success}",
                f"- risk_level：{tool_result.risk_level}",
                f"- confirmed：{tool_result.confirmed}",
                "",
                "### result",
                str(tool_result.result),
                "",
                "### error",
                str(tool_result.error_message or ""),
            ])

        return "\n".join(lines)

    def build_answer(
        self,
        user_request: str,
        selection: MCPToolSelection,
        tool_result: MCPToolExecutionResult | None,
    ) -> str:
        if not selection.tool_name:
            return (
                "这个问题不需要调用企业工具，我可以直接回答。"
                f"\n\n你刚才的问题是：{user_request}"
            )

        if not tool_result:
            return (
                f"我已经判断这个问题需要调用 `{selection.tool_name}`，"
                "但当前还没有执行工具。"
            )

        if not tool_result.success:
            return (
                f"我尝试调用 MCP 工具 `{tool_result.tool_name}`，"
                f"但调用失败：{tool_result.error_message}"
            )

        if selection.intent.value == "query_order":
            data = tool_result.result

            return (
                f"我帮你查了一下订单 `{data.get('order_id')}`。\n\n"
                f"当前状态：{data.get('status')}\n"
                f"物流信息：{data.get('logistics') or '暂无物流信息'}\n"
                f"订单金额：{data.get('amount', '未知')}\n\n"
                "这个结果是通过 MCP 订单工具查询到的。"
            )

        if selection.intent.value == "search_policy":
            return (
                "我查了一下企业规则，结果如下：\n\n"
                f"{tool_result.result}\n\n"
                "你可以基于这些规则再决定是否需要人工客服介入。"
            )

        if selection.intent.value == "query_customer":
            data = tool_result.result

            return (
                f"客户手机号：{data.get('mobile')}\n"
                f"客户等级：{data.get('level')}\n"
                f"客户标签：{', '.join(data.get('tags', []))}\n"
                f"近期订单：{', '.join(data.get('recent_orders', []))}"
            )

        if selection.intent.value == "refund_order":
            return (
                "退款工具已经执行完成。\n\n"
                f"执行结果：{tool_result.result}\n\n"
                "注意：生产环境中这类操作必须保留审批记录和审计日志。"
            )

        return (
            f"MCP 工具 `{tool_result.tool_name}` 调用成功。\n\n"
            f"结果：{tool_result.result}"
        )