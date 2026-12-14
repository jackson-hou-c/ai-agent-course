"""离线验证 C6 Golden Dataset、评估策略和 Ragas 适配器。

这些测试不启动 Elasticsearch、PostgreSQL 或 LLM Judge；数据库持久化和
真实检索运行由集成测试覆盖。
"""

from uuid import uuid4

import pytest

from app.ab_expert.agent.answer import AnswerDraft
from app.ab_expert.evaluation.comparison import compare_evaluation_reports
from app.ab_expert.evaluation.executor import KnowledgeCaseExecutor
from app.ab_expert.evaluation.golden_dataset import load_golden_dataset
from app.ab_expert.evaluation.ragas_judge import RagasJudge
from app.ab_expert.evaluation.runner import _ragas_retrieved_contexts
from app.ab_expert.evaluation.schemas import EvaluationStrategy
from app.ab_expert.retrieval.schemas import (
    EvidenceItem,
    EvidenceSource,
    RetrievalResponse,
)


class FixedMetric:
    """返回固定分数的 Ragas 异步指标替身。"""

    def __init__(self, value: float):
        self.value = value

    async def ascore(self, **kwargs):
        """返回固定评分。"""
        return type("MetricResult", (), {"value": self.value})()


def test_golden_dataset_is_versioned_and_hashed() -> None:
    """Golden Dataset 必须有固定版本、稳定 Case 和内容哈希。"""
    dataset = load_golden_dataset()

    assert dataset.name == "ab_expert_golden"
    assert dataset.version == "v1"
    assert len(dataset.sha256) == 64
    assert [case.case_key for case in dataset.cases] == [
        "resource-scheduling",
        "resource-live-state",
        "restricted-resource-doc",
    ]


def test_evaluation_strategies_map_to_safe_retrieval_options() -> None:
    """评估开关不能混入 tenant、ACL 或版本控制字段。"""
    bm25 = EvaluationStrategy.BM25_ONLY.retrieval_options()
    vector = EvaluationStrategy.VECTOR_ONLY.retrieval_options()
    hybrid = EvaluationStrategy.HYBRID_RRF.retrieval_options()
    rerank = EvaluationStrategy.HYBRID_RRF_RERANK.retrieval_options()

    assert bm25.use_bm25 and not bm25.use_vector and not bm25.use_reranker
    assert vector.use_vector and not vector.use_bm25 and not vector.use_reranker
    assert hybrid.use_bm25 and hybrid.use_vector and not hybrid.use_reranker
    assert rerank.use_bm25 and rerank.use_vector and rerank.use_reranker


def test_report_comparison_uses_first_run_as_baseline() -> None:
    """两次评估应输出同一指标相对基线的差值。"""
    comparison = compare_evaluation_reports(
        [
            {
                "run_id": "run-a",
                "strategy": "hybrid_rrf",
                "dataset": {"version": "v1"},
                "metrics": {"recall_at_k": 0.5},
            },
            {
                "run_id": "run-b",
                "strategy": "hybrid_rrf_rerank",
                "dataset": {"version": "v1"},
                "metrics": {"recall_at_k": 0.75},
            },
        ]
    )

    assert comparison["baseline_run_id"] == "run-a"
    assert comparison["comparisons"][1]["delta_vs_baseline"] == {
        "recall_at_k": 0.25
    }


class FixedRetrieval:
    """返回固定证据的 Retrieval 替身。"""

    async def retrieve(self, *, question, **kwargs):
        source = EvidenceSource(
            citation_id="资料 1",
            chunk_id=uuid4(),
            document_id=uuid4(),
            title="资源调度说明",
            heading="调度排查",
            section_path=["调度排查"],
            page_from=None,
            page_to=None,
            source_version="v1",
            source_uri=None,
            rerank_score=0.9,
        )
        return RetrievalResponse(
            original_query=question,
            rewritten_query=question,
            evidence=[
                EvidenceItem(
                    citation_id="资料 1",
                    child_chunk_id=source.chunk_id,
                    parent_chunk_id=None,
                    content="资料只说明通用排查步骤，不包含实时余量。",
                    source=source,
                )
            ],
            context="[资料 1] 资料只说明通用排查步骤，不包含实时余量。",
            sources=[source],
            embedding_profile="test_dense_v1",
        )


class AbstainingAnswerGenerator:
    """返回合法但拒答的结构化回答。"""

    async def generate(self, **kwargs):
        return AnswerDraft(
            status="abstained",
            answer="当前资料无法确认实时状态，需要转值班处理。",
        )


@pytest.mark.asyncio
async def test_ragas_context_includes_source_title_and_section() -> None:
    """Judge Context 必须保留标题和章节，避免丢失实体信息。"""
    output = await KnowledgeCaseExecutor(
        retrieval_service=FixedRetrieval(),
        answer_generator=AbstainingAnswerGenerator(),
    ).execute(
        case=load_golden_dataset().cases[0],
        strategy=EvaluationStrategy.HYBRID_RRF_RERANK,
        run_id="run-context",
    )

    contexts = _ragas_retrieved_contexts(output)

    assert output.retrieval.evidence
    assert "资源调度说明" in contexts[0]
    assert "调度排查" in contexts[0]


@pytest.mark.asyncio
async def test_evaluation_executor_maps_valid_abstain_to_transfer() -> None:
    """C6 执行器不能把合法 abstained 记录成 answered。"""
    executor = KnowledgeCaseExecutor(
        retrieval_service=FixedRetrieval(),
        answer_generator=AbstainingAnswerGenerator(),
    )

    output = await executor.execute(
        case=load_golden_dataset().cases[1],
        strategy=EvaluationStrategy.HYBRID_RRF_RERANK,
        run_id="run-test",
    )

    assert output.citation_valid is True
    assert output.answer_status == "transferred"


async def test_ragas_judge_adapter_collects_official_metric_values() -> None:
    """Ragas 适配器应读取官方指标的 value 并只返回聚合分数。"""
    judge = object.__new__(RagasJudge)
    judge.faithfulness = FixedMetric(0.9)
    judge.answer_relevancy = FixedMetric(0.8)
    judge.context_relevance = FixedMetric(0.7)
    judge.answer_correctness = FixedMetric(0.6)

    scores = await judge.score_case(
        question="资源调度怎么排查？",
        answer="检查资源池容量和任务优先级。",
        contexts=["检查资源池容量、任务优先级和后台调度状态。"],
        reference="检查资源池容量、任务优先级和后台调度状态。",
    )

    assert scores == {
        "ragas_faithfulness": 0.9,
        "ragas_answer_relevance": 0.8,
        "ragas_context_relevance": 0.7,
        "ragas_answer_correctness": 0.6,
        "ragas_metric_error_count": 0.0,
    }
