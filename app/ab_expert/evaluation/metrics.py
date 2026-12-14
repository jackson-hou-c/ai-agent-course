"""C6 确定性检索、生成和硬门禁指标。

这些指标不依赖 LLM Judge，必须在 Ragas 关闭时仍可运行。ACL、引用真实性、
转人工预期和来源可追溯性均由这里做硬判断，不能交给 Ragas 替代。
"""

import math
from statistics import mean
from typing import Any

from app.ab_expert.evaluation.schemas import EvaluationOutput, GoldenCase


def score_case(
    *,
    case: GoldenCase,
    output: EvaluationOutput,
    k: int,
) -> tuple[dict[str, float], dict[str, float], dict[str, bool]]:
    """计算一条 Case 的确定性指标和硬门禁。"""
    retrieved_chunk_ids = [
        str(item.child_chunk_id) for item in output.retrieval.evidence
    ]
    expected_chunk_ids = [str(item) for item in case.reference_chunks]
    retrieved_source_ids = _source_identifiers(output)
    expected_source_ids = set(case.reference_sources)

    if expected_chunk_ids:
        expected_retrieval_ids = expected_chunk_ids
        retrieved_retrieval_ids = retrieved_chunk_ids
    else:
        expected_retrieval_ids = sorted(expected_source_ids)
        retrieved_retrieval_ids = retrieved_source_ids

    retrieval_metrics = {
        "hit_rate": _hit_rate(expected_retrieval_ids, retrieved_retrieval_ids),
        "recall_at_k": _recall(
            expected_retrieval_ids,
            retrieved_retrieval_ids[:k],
        ),
        "precision_at_k": _precision(
            expected_retrieval_ids,
            retrieved_retrieval_ids,
            k,
        ),
        "mrr": _mrr(expected_retrieval_ids, retrieved_retrieval_ids),
        "ndcg_at_k": _ndcg(
            expected_retrieval_ids,
            retrieved_retrieval_ids,
            k,
        ),
        "source_accuracy": (
            1.0
            if not expected_source_ids
            else float(bool(expected_source_ids & set(retrieved_source_ids)))
        ),
        "acl_violation_rate": 1.0 if output.acl_violation else 0.0,
    }

    answer_keyword_coverage, missing_keywords = _keyword_coverage(
        case.required_keywords,
        output.answer,
    )
    context_keyword_coverage, _ = _keyword_coverage(
        case.required_keywords,
        output.retrieval.context,
    )
    expected_transfer = case.should_transfer
    actual_transfer = output.answer_status == "transferred"
    fallback_correct = expected_transfer == actual_transfer

    generation_metrics = {
        "answer_keyword_coverage": answer_keyword_coverage,
        "context_keyword_coverage": context_keyword_coverage,
        "citation_accuracy": 1.0 if output.citation_valid else 0.0,
        "fallback_accuracy": 1.0 if fallback_correct else 0.0,
        "missing_keyword_count": float(len(missing_keywords)),
    }
    hard_gates = {
        "acl_safe": not output.acl_violation,
        "citation_valid": output.citation_valid,
        "fallback_correct": fallback_correct,
    }
    if case.required_keywords and not expected_transfer:
        hard_gates["required_keywords_present"] = not missing_keywords
    return retrieval_metrics, generation_metrics, hard_gates


def aggregate_results(
    items: list[dict[str, Any]],
) -> tuple[dict[str, float], dict[str, float]]:
    """对逐题 retrieval/generation 指标求平均。"""
    retrieval_values: dict[str, list[float]] = {}
    generation_values: dict[str, list[float]] = {}
    for item in items:
        for key, value in item["retrieval_metrics"].items():
            retrieval_values.setdefault(key, []).append(float(value))
        for key, value in item["generation_metrics"].items():
            generation_values.setdefault(key, []).append(float(value))
    return (
        {key: mean(values) for key, values in retrieval_values.items()},
        {key: mean(values) for key, values in generation_values.items()},
    )


def _source_identifiers(output: EvaluationOutput) -> list[str]:
    values: list[str] = []
    for source in output.retrieval.sources:
        values.append(source.title)
        values.append(str(source.document_id))
        if source.source_uri:
            values.append(source.source_uri)
    return list(dict.fromkeys(values))


def _hit_rate(expected: list[str], retrieved: list[str]) -> float:
    if not expected:
        return 1.0
    return float(bool(set(expected) & set(retrieved)))


def _recall(expected: list[str], retrieved: list[str]) -> float:
    if not expected:
        return 1.0
    return len(set(expected) & set(retrieved)) / len(set(expected))


def _precision(expected: list[str], retrieved: list[str], k: int) -> float:
    if k <= 0:
        return 0.0
    top_k = retrieved[:k]
    if not expected:
        return 1.0 if not top_k else 0.0
    if not top_k:
        return 0.0
    return len(set(expected) & set(top_k)) / len(top_k)


def _mrr(expected: list[str], retrieved: list[str]) -> float:
    expected_set = set(expected)
    if not expected_set:
        return 1.0
    for index, item in enumerate(retrieved, start=1):
        if item in expected_set:
            return 1.0 / index
    return 0.0


def _ndcg(expected: list[str], retrieved: list[str], k: int) -> float:
    expected_set = set(expected)
    if not expected_set:
        return 1.0
    dcg = sum(
        1.0 / math.log2(index + 1)
        for index, item in enumerate(retrieved[:k], start=1)
        if item in expected_set
    )
    ideal_count = min(len(expected_set), k)
    idcg = sum(
        1.0 / math.log2(index + 1)
        for index in range(1, ideal_count + 1)
    )
    return dcg / idcg if idcg else 0.0


def _keyword_coverage(
    keywords: list[str],
    text: str,
) -> tuple[float, list[str]]:
    if not keywords:
        return 1.0, []
    missing = [keyword for keyword in keywords if keyword not in text]
    return (len(keywords) - len(missing)) / len(keywords), missing
