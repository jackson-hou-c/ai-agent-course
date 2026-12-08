from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class AgentMCPStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    WAITING_APPROVAL = "waiting_approval"
    NO_TOOL_NEEDED = "no_tool_needed"


class AgentMCPIntent(str, Enum):
    QUERY_ORDER = "query_order"
    SEARCH_POLICY = "search_policy"
    QUERY_CUSTOMER = "query_customer"
    REFUND_ORDER = "refund_order"
    GENERAL_CHAT = "general_chat"


@dataclass
class MCPDiscoveredTool:
    name: str
    description: str
    risk_level: str = "low"
    read_only: bool = True
    required_roles: list[str] = field(default_factory=list)


@dataclass
class MCPToolSelection:
    intent: AgentMCPIntent
    tool_name: str | None
    arguments: dict[str, Any]
    reason: str
    confidence: float = 0.8


@dataclass
class MCPToolExecutionResult:
    tool_name: str
    success: bool
    result: Any = None
    error_message: str | None = None
    risk_level: str = "low"
    confirmed: bool = False


@dataclass
class MCPApprovalRequest:
    approval_id: str
    user_id: str
    tenant_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str
    risk_level: str = "high"
    status: str = "pending"


@dataclass
class AgentMCPRunRequest:
    user_request: str
    user_id: str = "anonymous"
    tenant_id: str = "tenant_001"
    role: str = "customer_service"
    confirmed_approval_id: str | None = None


@dataclass
class AgentMCPRunResult:
    status: AgentMCPStatus
    user_request: str
    intent: AgentMCPIntent
    selected_tool: MCPToolSelection | None
    tool_result: MCPToolExecutionResult | None
    final_answer: str
    approval_request: MCPApprovalRequest | None = None
    context: str | None = None
    trace: list[str] = field(default_factory=list)