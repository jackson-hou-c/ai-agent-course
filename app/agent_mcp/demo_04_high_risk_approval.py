from app.agent_mcp.service import agent_mcp_service


def main():
    user_request = "帮订单 10003 发起退款"

    print("第一次调用：")
    first = agent_mcp_service.run(
        user_request=user_request,
        user_id="admin_001",
        role="admin",
    )

    print("status:", first["status"])
    print("final_answer:", first["final_answer"])
    print("approval_request:", first["approval_request"])

    approval_id = first["approval_request"]["approval_id"]

    print("=" * 120)
    print("确认审批：")
    approved = agent_mcp_service.approve(approval_id)
    print(approved)

    print("=" * 120)
    print("第二次调用，带 confirmed_approval_id：")
    second = agent_mcp_service.run(
        user_request=user_request,
        user_id="admin_001",
        role="admin",
        confirmed_approval_id=approval_id,
    )

    print("status:", second["status"])
    print("tool_result:", second["tool_result"])
    print("final_answer:")
    print(second["final_answer"])
    print("trace:")
    for item in second["trace"]:
        print("-", item)


if __name__ == "__main__":
    main()