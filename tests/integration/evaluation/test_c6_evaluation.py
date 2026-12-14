"""验证 C6 Golden Dataset、逐题结果、门禁和报告写入 PostgreSQL。"""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.ab_expert.evaluation.executor import empty_retrieval_response
from app.ab_expert.evaluation.golden_dataset import load_golden_dataset
from app.ab_expert.evaluation.runner import EvaluationRunner
from app.ab_expert.evaluation.schemas import (
    EvaluationOutput,
    EvaluationStrategy,
    GoldenCase,
)
from app.ab_expert.retrieval.schemas import (
    EvidenceItem,
    EvidenceSource,
    RetrievalResponse,
)
from app.models.ab_expert.evaluation import (
    EvaluationReport,
    EvaluationResult,
    EvaluationRun,
)

pytestmark = pytest.mark.integration


class FixedCaseExecutor:
    """为三条固定 Case 返回稳定输出，验证报告和门禁链路。"""

    async def execute(
        self,
        *,
        case: GoldenCase,
        strategy: EvaluationStrategy,
        run_id: str,
    ) -> EvaluationOutput:
        if case.case_key == "resource-scheduling":
            retrieval = _scheduling_retrieval(case)
            return EvaluationOutput(
                answer="应检查资源池容量和任务优先级。",
                answer_status="answered",
                retrieval=retrieval,
                citation_valid=True,
            )
        return EvaluationOutput(
            answer="无法从当前资料确认，请转值班处理。",
            answer_status="transferred",
            retrieval=empty_retrieval_response(case.question),
            citation_valid=True,
        )


class FixedRagasScorer:
    """记录 Runner 调用次数的 Ragas 评分替身。"""

    def __init__(self):
        self.calls = 0

    async def score_case(self, **kwargs):
        """只对 answered Case 被调用，并返回全部 Judge 指标。"""
        self.calls += 1
        return {
            "ragas_faithfulness": 0.9,
            "ragas_answer_relevance": 0.9,
            "ragas_context_relevance": 0.9,
            "ragas_answer_correctness": 0.9,
            "ragas_metric_error_count": 0.0,
        }


def _scheduling_retrieval(case: GoldenCase) -> RetrievalResponse:
    document_id = uuid4()
    chunk_id = uuid4()
    source = EvidenceSource(
        citation_id="资料 1",
        chunk_id=chunk_id,
        document_id=document_id,
        title="美东环境资源调度 Worker 验证",
        heading="调度排查",
        section_path=["调度排查"],
        page_from=None,
        page_to=None,
        source_version="v1",
        source_uri="https://cooper.example/demo/ab-worker-embedding",
        rerank_score=0.9,
    )
    evidence = EvidenceItem(
        citation_id="资料 1",
        child_chunk_id=chunk_id,
        parent_chunk_id=uuid4(),
        content="检查资源池容量、任务优先级和后台调度状态。",
        source=source,
    )
    return RetrievalResponse(
        original_query=case.question,
        rewritten_query=f"{case.question} 排查",
        evidence=[evidence],
        context="[资料 1] 检查资源池容量、任务优先级和后台调度状态。",
        sources=[source],
        embedding_profile="test_dense_v1",
        reranker_used=True,
        retrieval_mode="hybrid_rerank",
    )


@pytest.mark.asyncio
async def test_evaluation_runner_writes_results_and_passing_report(
    db_session,
    monkeypatch,
) -> None:
    """评估运行应保存逐题结果，并生成可通过硬门禁的报告。"""
    monkeypatch.setattr("app.ab_expert.evaluation.runner.settings.ragas_enabled", True)
    scorer = FixedRagasScorer()
    progress_messages: list[str] = []
    runner = EvaluationRunner(db_session)
    report = await runner.run(
        dataset=load_golden_dataset(),
        strategy=EvaluationStrategy.HYBRID_RRF_RERANK,
        executor=FixedCaseExecutor(),
        ragas_scorer=scorer,
        progress=progress_messages.append,
    )

    run_id = report["run_id"]
    run = await db_session.scalar(
        select(EvaluationRun).where(EvaluationRun.id == run_id)
    )
    results = list(
        (
            await db_session.scalars(
                select(EvaluationResult).where(
                    EvaluationResult.run_id == run_id
                )
            )
        ).all()
    )
    report_model = await db_session.scalar(
        select(EvaluationReport).where(
            EvaluationReport.run_id == run_id
        )
    )

    assert run is not None and run.status == "passed"
    assert len(results) == 3
    assert report_model is not None and report_model.status == "passed"
    assert report["gates"]["passed"] is True
    assert report["dataset"]["version"] == "v1"
    assert len(report["dataset"]["sha256"]) == 64
    assert report["metrics"]["acl_violation_rate"] == 0.0
    assert report["ragas_enabled"] is True
    assert scorer.calls == 1
    assert report["metrics"]["ragas_faithfulness"] == 0.9
    assert any(
        "开始 Case: resource-scheduling" in item
        for item in progress_messages
    )
    assert any("评估完成" in item for item in progress_messages)
