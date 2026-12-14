"""确定性业务路由。"""

import re
from enum import StrEnum


class ExpertRoute(StrEnum):
    """C5 四类业务路由。"""

    SET_DUTY = "SET_DUTY"
    TRANSFER = "TRANSFER"
    HISTORY = "HISTORY"
    KNOWLEDGE_QA = "KNOWLEDGE_QA"


class RouteDecision(StrEnum):
    """条件边使用的最小路由结果。"""


def route_question(question: str) -> tuple[ExpertRoute, str, str | None]:
    """识别明确口令并返回路由、原因和可选值班目标 LDAP。

    规则优先级固定为：
    SET_DUTY > TRANSFER > HISTORY > KNOWLEDGE_QA
    """
    normalized = re.sub(r"\s+", " ", question).strip()

    if any(term in normalized for term in ("设置值班", "值班设置为", "值班改成")):
        target = _extract_duty_target(normalized)
        return ExpertRoute.SET_DUTY, "explicit_set_duty_command", target

    if any(term in normalized for term in ("转人工", "找人工", "找值班", "人工介入")):
        return ExpertRoute.TRANSFER, "explicit_transfer_command", None

    if any(
        term in normalized
        for term in ("我之前问过什么", "我的历史", "历史提问", "总结今天的问题")
    ):
        return ExpertRoute.HISTORY, "explicit_history_command", None

    return ExpertRoute.KNOWLEDGE_QA, "default_knowledge_question", None


def _extract_duty_target(question: str) -> str | None:
    """从简单值班口令提取目标 LDAP，未提供时由节点使用当前用户。"""
    patterns = [
        r"(?:值班设置为|值班改成|设置值班为|设置值班)\s*[@：:]?\s*([A-Za-z0-9._-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, question)
        if match:
            return match.group(1)
    return None
