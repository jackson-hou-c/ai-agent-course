"""AB 业务 Query Understanding 和确定性 Query Rewrite。"""

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class QueryRewriteResult:
    """规则改写结果，不包含任何权限字段。"""

    original_query: str
    rewritten_query: str
    keywords: list[str] = field(default_factory=list)
    environment: str | None = None
    platforms: list[str] = field(default_factory=list)
    problem_type: str | None = None


class AbQueryRewriter:
    """基于业务词典补充检索表达。

    C4 首版使用确定性规则，避免在线 Query Rewrite 增加一个 LLM 依赖。
    C5 可以在保持返回结构不变的前提下替换为结构化 LLM Chain。
    """

    KEYWORD_GROUPS = {
        "troubleshooting": ["排查", "报错", "失败", "没数据", "等待", "卡住", "超时"],
        "metric": ["指标", "P值", "置信区间", "CUPED", "GST", "MDE"],
        "traffic": ["分流", "分组", "流量", "放量", "白名单", "灰度"],
        "experiment": ["实验", "正交", "空白组", "holdout", "长期实验"],
    }

    def rewrite(self, question: str) -> QueryRewriteResult:
        normalized = re.sub(r"\s+", " ", question).strip()
        keywords: list[str] = []
        problem_type: str | None = None

        for group, terms in self.KEYWORD_GROUPS.items():
            matched = [term for term in terms if term.lower() in normalized.lower()]
            if matched:
                problem_type = problem_type or group
                keywords.extend(matched)

        if problem_type == "troubleshooting":
            # 排障口语经常只描述“卡住/没数据”，补充“排查”提升文档召回。
            keywords.append("排查")

        environment = None
        for candidate in ("美东", "美西", "国内", "海外"):
            if candidate in normalized:
                environment = candidate
                keywords.append(candidate)
                break

        platforms = [
            name
            for name in ("AB平台", "评估大师", "DSIM")
            if name.lower() in normalized.lower()
        ]
        if platforms:
            keywords.extend(platforms)

        keywords = list(dict.fromkeys(keywords))
        rewritten_query = normalized
        if keywords:
            rewritten_query = f"{normalized} {' '.join(keywords)}"

        return QueryRewriteResult(
            original_query=question,
            rewritten_query=rewritten_query,
            keywords=keywords,
            environment=environment,
            platforms=platforms,
            problem_type=problem_type,
        )
