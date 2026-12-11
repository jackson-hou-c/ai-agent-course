"""校验 C2 值班请求和历史摘要器的离线行为。"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.ab_expert.schemas.duty import SetDutyRequest
from app.ab_expert.services.history_service import RuleBasedHistorySummarizer
from app.models.ab_expert.business import QATurn


def test_channel_duty_requires_channel_id() -> None:
    """群值班没有 channel_id 时必须在请求模型层拒绝。"""
    with pytest.raises(ValidationError, match="channel_id"):
        SetDutyRequest(target_ldap="zhangsan", scope="channel")


def test_global_duty_rejects_channel_id() -> None:
    """全局值班不能同时携带群 ID，避免作用域含义不明确。"""
    with pytest.raises(ValidationError, match="channel_id"):
        SetDutyRequest(
            target_ldap="zhangsan",
            scope="global",
            channel_id="channel-1",
        )


@pytest.mark.asyncio
async def test_rule_based_history_summary_uses_only_recorded_turns() -> None:
    """C2 摘要器应确定性复述 PostgreSQL 轮次，不依赖外部模型。"""
    turn = QATurn(
        id=uuid4(),
        tenant_id="tenant-1",
        message_key="message-1",
        profile_id=uuid4(),
        inbound_ticket_id=uuid4(),
        question="空白组为什么没有流量？",
        answer="请检查分流和灰度配置。",
        answer_type="A",
        sources_json=[],
        trace_id="trace-1",
        created_at=datetime(2026, 12, 11, 10, 0, tzinfo=UTC),
    )

    summary = await RuleBasedHistorySummarizer().summarize(
        question="请总结我的历史提问",
        turns=[turn],
    )

    assert "共有 1 轮" in summary
    assert "空白组为什么没有流量" in summary
    assert "自动答复" in summary
