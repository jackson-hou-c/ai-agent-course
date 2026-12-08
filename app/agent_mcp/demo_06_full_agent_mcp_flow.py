from app.agent_mcp.service import agent_mcp_service


def main():
    cases = [
        {
            "user_request": "帮我查一下订单 10001 到哪了",
            "role": "customer_service",
            "user_id": "u_10001",
        },
        {
            "user_request": "订单未发货可以退款吗？",
            "role": "customer_service",
            "user_id": "u_10001",
        },
        {
            "user_request": "帮订单 10003 发起退款",
            "role": "admin",
            "user_id": "admin_001",
        },
    ]

    for case in cases:
        print("用户问题：", case["user_request"])

        result = agent_mcp_service.run(
            user_request=case["user_request"],
            user_id=case["user_id"],
            role=case["role"],
        )

        print("第一次状态：", result["status"])

        if result["status"] == "waiting_approval":
            approval_id = result["approval_request"]["approval_id"]
            print("需要确认 approval_id：", approval_id)

            agent_mcp_service.approve(approval_id)

            result = agent_mcp_service.run(
                user_request=case["user_request"],
                user_id=case["user_id"],
                role=case["role"],
                confirmed_approval_id=approval_id,
            )

            print("确认后状态：", result["status"])

        print("最终回答：")
        print(result["final_answer"])

        print("Trace:")
        for item in result["trace"]:
            print("-", item)

        print("=" * 120)


if __name__ == "__main__":
    main()