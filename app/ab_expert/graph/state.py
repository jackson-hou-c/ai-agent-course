"""LangGraph C5 运行状态定义。"""

from typing import Any, TypedDict


class ExpertGraphState(TypedDict, total=False):
    """一次 DChat 消息的业务运行状态。

    Graph State 只保存本次运行所需的 ID、路由和中间结果。文档正文、最终
    答案和工单仍以 PostgreSQL 为长期真值。
    """

    run_id: str
    trace_id: str
    tenant_id: str
    message_key: str
    ticket_id: str
    user_id: str
    username: str
    user_role: str
    groups: list[str]
    orgs: list[str]
    channel_id: str
    bot_id: str
    question: str

    route: str
    route_reason: str
    duty_target: str | None
    duty_ldap: str | None

    retrieval: dict[str, Any] | None
    evidence_status: str
    fallback_reason: str | None

    draft_answer: str | None
    draft_answer_status: str | None
    final_answer: str | None
    citations: list[dict[str, Any]]
    answer_status: str
    citation_valid: bool

    errors: list[str]
    timings: dict[str, float]


def create_initial_state(
    *,
    run_id: str,
    trace_id: str,
    tenant_id: str,
    message_key: str,
    ticket_id: str,
    user_id: str,
    username: str,
    user_role: str,
    groups: list[str],
    orgs: list[str],
    channel_id: str,
    bot_id: str,
    question: str,
) -> ExpertGraphState:
    """创建 Graph 输入，显式包含可信身份字段。"""
    return ExpertGraphState(
        run_id=run_id,
        trace_id=trace_id,
        tenant_id=tenant_id,
        message_key=message_key,
        ticket_id=ticket_id,
        user_id=user_id,
        username=username,
        user_role=user_role,
        groups=groups,
        orgs=orgs,
        channel_id=channel_id,
        bot_id=bot_id,
        question=question,
        errors=[],
        timings={},
    )
