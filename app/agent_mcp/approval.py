import uuid

from app.agent_mcp.schemas import MCPApprovalRequest


class MCPApprovalStore:
    def __init__(self):
        self.approvals: dict[str, MCPApprovalRequest] = {}

    def create_approval(
        self,
        user_id: str,
        tenant_id: str,
        tool_name: str,
        arguments: dict,
        reason: str,
        risk_level: str = "high",
    ) -> MCPApprovalRequest:
        approval = MCPApprovalRequest(
            approval_id=f"approval_{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            tenant_id=tenant_id,
            tool_name=tool_name,
            arguments=arguments,
            reason=reason,
            risk_level=risk_level,
            status="pending",
        )

        self.approvals[approval.approval_id] = approval

        return approval

    def get(
        self,
        approval_id: str,
    ) -> MCPApprovalRequest | None:
        return self.approvals.get(approval_id)

    def approve(
        self,
        approval_id: str,
    ) -> MCPApprovalRequest:
        approval = self.approvals.get(approval_id)

        if not approval:
            raise ValueError(
                f"Approval 不存在：{approval_id}"
            )

        approval.status = "approved"

        return approval

    def reject(
        self,
        approval_id: str,
    ) -> MCPApprovalRequest:
        approval = self.approvals.get(approval_id)

        if not approval:
            raise ValueError(
                f"Approval 不存在：{approval_id}"
            )

        approval.status = "rejected"

        return approval

    def list_all(self) -> list[MCPApprovalRequest]:
        return list(self.approvals.values())


mcp_approval_store = MCPApprovalStore()