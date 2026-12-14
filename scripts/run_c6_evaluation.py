"""运行 C6 Golden Dataset，并输出可复现的 Ragas/确定性评估报告。

该脚本只执行离线检索和回答，不发送 DChat，也不写用户 qa_turn。默认使用
确定性 Answer Generator，便于在没有 LLM Key 时验证评估基础设施：

    uv run python -m scripts.run_c6_evaluation --strategy hybrid_rrf_rerank

需要真实 Ragas LLM Judge 时，在 .env 设置 RAGAS_ENABLED=true，并使用：

    uv run python -m scripts.run_c6_evaluation \
      --strategy all --answer-mode llm
"""

import argparse
import asyncio
import json
import sys

from app.ab_expert.agent.answer import (
    DeterministicAnswerGenerator,
    LangChainAnswerGenerator,
)
from app.ab_expert.evaluation.executor import KnowledgeCaseExecutor
from app.ab_expert.evaluation.golden_dataset import load_golden_dataset
from app.ab_expert.evaluation.ragas_judge import RagasJudge
from app.ab_expert.evaluation.runner import EvaluationRunner
from app.ab_expert.evaluation.schemas import EvaluationStrategy
from app.ab_expert.ingestion.embedding import (
    DeterministicTestEmbeddingGateway,
    HttpEmbeddingGateway,
)
from app.ab_expert.retrieval.reranker import (
    DeterministicTestReranker,
    HttpRerankerGateway,
)
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.core.config import settings
from app.db.session import AsyncSessionLocal


async def main() -> None:
    """解析参数并顺序运行一个或全部检索策略。"""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--strategy",
        choices=[strategy.value for strategy in EvaluationStrategy] + ["all"],
        default=EvaluationStrategy.HYBRID_RRF_RERANK.value,
    )
    parser.add_argument(
        "--embedding-mode",
        choices=["http", "deterministic"],
        default="http",
    )
    parser.add_argument(
        "--reranker-mode",
        choices=["http", "deterministic"],
        default="http",
    )
    parser.add_argument(
        "--answer-mode",
        choices=["deterministic", "llm"],
        default="deterministic",
    )
    args = parser.parse_args()

    dataset = load_golden_dataset()
    _progress(
        f"加载数据集 {dataset.name}:{dataset.version}，"
        f"Case 数={len(dataset.cases)}"
    )
    strategies = (
        list(EvaluationStrategy)
        if args.strategy == "all"
        else [EvaluationStrategy(args.strategy)]
    )
    ragas_scorer = RagasJudge.create()

    async with AsyncSessionLocal() as session:
        embedding = (
            DeterministicTestEmbeddingGateway(profile="test_dense_v1")
            if args.embedding_mode == "deterministic"
            else HttpEmbeddingGateway()
        )
        reranker = (
            DeterministicTestReranker()
            if args.reranker_mode == "deterministic"
            else HttpRerankerGateway()
        )
        retrieval_service = KnowledgeRetrievalService(
            session,
            embedding_gateway=embedding,
            reranker=reranker,
        )
        executor = KnowledgeCaseExecutor(
            retrieval_service=retrieval_service,
            answer_generator=(
                DeterministicAnswerGenerator()
                if args.answer_mode == "deterministic"
                else LangChainAnswerGenerator()
            ),
        )
        runner = EvaluationRunner(session)
        reports = []
        try:
            for strategy in strategies:
                _progress(f"开始策略：{strategy.value}")
                report = await runner.run(
                    dataset=dataset,
                    strategy=strategy,
                    executor=executor,
                    ragas_scorer=ragas_scorer,
                    progress=_progress,
                )
                reports.append(report)
        finally:
            await retrieval_service.close()

    print(
        json.dumps(
            {
                "tenant_id": settings.ab_expert_tenant_id,
                "dataset": f"{dataset.name}:{dataset.version}",
                "ragas_enabled": ragas_scorer is not None,
                "reports": reports,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _progress(message: str) -> None:
    """把进度写到 stderr，保证终端立即可见且不污染最终 JSON。"""
    print(f"[C6] {message}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
