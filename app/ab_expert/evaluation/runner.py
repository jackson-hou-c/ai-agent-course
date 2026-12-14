"""C6 评估运行器、门禁和可复现报告。"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.agent.answer import ANSWER_PROMPT_VERSION
from app.ab_expert.evaluation.executor import (
    CaseExecutor,
    empty_retrieval_response,
)
from app.ab_expert.evaluation.metrics import aggregate_results, score_case
from app.ab_expert.evaluation.ragas_judge import RagasScorer
from app.ab_expert.evaluation.schemas import (
    EvaluationOutput,
    EvaluationStrategy,
    GoldenDataset,
)
from app.ab_expert.repositories import EvaluationRepository
from app.core.config import settings


class EvaluationRunner:
    """把 Golden Dataset 执行、指标、门禁和报告写入 PostgreSQL。"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = EvaluationRepository(session)

    async def run(
        self,
        *,
        dataset: GoldenDataset,
        strategy: EvaluationStrategy,
        executor: CaseExecutor,
        ragas_scorer: RagasScorer | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """运行一个固定策略并返回可比较的完整报告。"""
        self._emit(
            progress,
            f"保存数据集 {dataset.name}:{dataset.version}",
        )
        dataset_model = await self._persist_dataset(dataset)

        async with self.session.begin():
            run = await self.repository.create_run(
                tenant_id=settings.ab_expert_tenant_id,
                dataset_id=dataset_model.id,
                embedding_profile=settings.embedding_profile,
                code_commit=_resolve_code_commit(),
                reranker_profile=(
                    settings.reranker_model
                    if strategy.retrieval_options().use_reranker
                    else None
                ),
                llm_model=settings.default_model,
                prompt_version=ANSWER_PROMPT_VERSION,
                retrieval_config={
                    "strategy": strategy.value,
                    **strategy.retrieval_options().model_dump(),
                    "dataset_sha256": dataset.sha256,
                },
            )
            run_id = run.id

        self._emit(
            progress,
            f"创建评估 Run {run_id}，策略={strategy.value}，"
            f"Ragas={'on' if ragas_scorer else 'off'}",
        )
        await self._mark_running(run_id)
        case_reports: list[dict[str, Any]] = []
        try:
            for index, case in enumerate(dataset.cases, start=1):
                self._emit(
                    progress,
                    f"[{index}/{len(dataset.cases)}] 开始 Case: "
                    f"{case.case_key}",
                )
                report = await self._evaluate_case(
                    run_id=run_id,
                    case=case,
                    strategy=strategy,
                    executor=executor,
                    ragas_scorer=ragas_scorer,
                )
                case_reports.append(report)
                self._emit(
                    progress,
                    f"[{index}/{len(dataset.cases)}] 完成 Case: "
                    f"{case.case_key}，耗时={report['latency_ms']}ms",
                )

            retrieval_metrics, generation_metrics = aggregate_results(
                case_reports
            )
            metrics = {**retrieval_metrics, **generation_metrics}
            gates = self._build_gates(metrics)
            status = "passed" if gates["passed"] else "failed"
            report = {
                "dataset": {
                    "name": dataset.name,
                    "version": dataset.version,
                    "sha256": dataset.sha256,
                },
                "strategy": strategy.value,
                "code_commit": _resolve_code_commit(),
                "embedding_profile": settings.embedding_profile,
                "reranker_profile": settings.reranker_model,
                "llm_model": settings.default_model,
                "prompt_version": ANSWER_PROMPT_VERSION,
                "ragas_enabled": ragas_scorer is not None,
                "case_count": len(case_reports),
                "metrics": metrics,
                "gates": gates,
                "generated_at": datetime.now(UTC).isoformat(),
            }
            await self._save_final_report(
                run_id=run_id,
                status=status,
                metrics=metrics,
                gates=gates,
                report=report,
            )
            self._emit(progress, f"评估完成，状态={status}")
            return {"run_id": str(run_id), **report}
        except Exception as exc:
            await self._mark_failed(run_id=run_id, error=exc)
            self._emit(progress, f"评估失败：{type(exc).__name__}")
            raise

    @staticmethod
    def _emit(
        progress: Callable[[str], None] | None,
        message: str,
    ) -> None:
        """向调用方发送进度，不参与数据库事务。"""
        if progress is not None:
            progress(message)

    async def _persist_dataset(self, dataset: GoldenDataset):
        """以 tenant/name/version 幂等保存数据集和 Case。"""
        async with self.session.begin():
            dataset_model, _ = await self.repository.get_or_create_dataset(
                tenant_id=settings.ab_expert_tenant_id,
                name=dataset.name,
                version=dataset.version,
                source=dataset.source,
                description=dataset.description,
                metadata={"sha256": dataset.sha256},
            )
            for case in dataset.cases:
                await self.repository.get_or_create_case(
                    tenant_id=settings.ab_expert_tenant_id,
                    dataset_id=dataset_model.id,
                    case_key=case.case_key,
                    question=case.question,
                    expected_answer=case.reference_answer,
                    expected_source_ids=case.reference_sources,
                    expected_chunk_ids=case.reference_chunks,
                    required_keywords=case.required_keywords,
                    should_abstain=case.should_abstain,
                    should_transfer=case.should_transfer,
                    metadata_filter=case.metadata_filter,
                )
            return dataset_model

    async def _evaluate_case(
        self,
        *,
        run_id,
        case,
        strategy: EvaluationStrategy,
        executor: CaseExecutor,
        ragas_scorer: RagasScorer | None,
    ) -> dict[str, Any]:
        """执行并保存一条 Case，单题异常不终止整个评估集。"""
        started = time.perf_counter()
        error_reason = None
        try:
            output = await executor.execute(
                case=case,
                strategy=strategy,
                run_id=str(run_id),
            )
        except Exception as exc:
            error_reason = type(exc).__name__
            output = EvaluationOutput(
                answer="评估执行失败。",
                answer_status="failed",
                retrieval=empty_retrieval_response(case.question),
                citation_valid=False,
                acl_violation=False,
            )

        # 检索会开启 SQLAlchemy 隐式只读事务。先释放连接，再进行可能较慢的
        # Ragas LLM Judge，避免评估期间长期占用数据库连接。
        await self.session.commit()
        retrieval_metrics, generation_metrics, hard_gates = score_case(
            case=case,
            output=output,
            k=settings.rag_final_k,
        )
        if ragas_scorer is not None and output.answer_status == "answered":
            ragas_scores = await ragas_scorer.score_case(
                question=case.question,
                answer=output.answer,
                contexts=_ragas_retrieved_contexts(output),
                reference=case.reference_answer,
            )
            generation_metrics.update(ragas_scores)
            hard_gates["ragas_metric_errors_zero"] = (
                ragas_scores.get("ragas_metric_error_count", 0.0) == 0.0
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        async with self.session.begin():
            case_model, _ = await self.repository.get_or_create_case(
                tenant_id=settings.ab_expert_tenant_id,
                dataset_id=(
                    await self.repository.get_run(
                        tenant_id=settings.ab_expert_tenant_id,
                        run_id=run_id,
                    )
                ).dataset_id,
                case_key=case.case_key,
                question=case.question,
                expected_answer=case.reference_answer,
                expected_source_ids=case.reference_sources,
                expected_chunk_ids=case.reference_chunks,
                required_keywords=case.required_keywords,
                should_abstain=case.should_abstain,
                should_transfer=case.should_transfer,
                metadata_filter=case.metadata_filter,
            )
            await self.repository.add_result(
                tenant_id=settings.ab_expert_tenant_id,
                run_id=run_id,
                case_id=case_model.id,
                answer=output.answer,
                context=output.retrieval.context,
                sources=[
                    source.model_dump(mode="json")
                    for source in output.retrieval.sources
                ],
                retrieval_metrics=retrieval_metrics,
                generation_metrics=generation_metrics,
                error_reason=error_reason,
            )
        return {
            "case_key": case.case_key,
            "retrieval_metrics": retrieval_metrics,
            "generation_metrics": generation_metrics,
            "hard_gates": hard_gates,
            "latency_ms": latency_ms,
        }

    async def _mark_running(self, run_id) -> None:
        async with self.session.begin():
            await self.repository.mark_run_running(run_id=run_id)

    async def _save_final_report(
        self,
        *,
        run_id,
        status: str,
        metrics: dict[str, float],
        gates: dict[str, Any],
        report: dict[str, Any],
    ) -> None:
        async with self.session.begin():
            await self.repository.finish_run(
                run_id=run_id,
                status=status,
                summary={
                    "metrics": metrics,
                    "gates": gates,
                },
            )
            await self.repository.add_report(
                tenant_id=settings.ab_expert_tenant_id,
                run_id=run_id,
                status=status,
                metrics=metrics,
                gates=gates,
                report=report,
            )

    async def _mark_failed(self, *, run_id, error: Exception) -> None:
        await self.session.rollback()
        async with self.session.begin():
            await self.repository.finish_run(
                run_id=run_id,
                status="failed",
                summary={"error_type": type(error).__name__},
            )

    def _build_gates(self, metrics: dict[str, float]) -> dict[str, Any]:
        """组合业务硬门禁和可配置 Ragas 阀值。"""
        checks: dict[str, Any] = {}

        def check(
            name: str,
            actual: float | None,
            minimum: float = 0.0,
            maximum: float | None = None,
        ) -> None:
            passed = actual is not None
            if actual is not None and maximum is not None:
                passed = actual <= maximum
            elif actual is not None:
                passed = actual >= minimum
            checks[name] = {
                "actual": actual,
                "minimum": minimum,
                "maximum": maximum,
                "passed": passed,
            }

        check(
            "acl_violation_rate",
            metrics.get("acl_violation_rate"),
            maximum=0.0,
        )
        check("citation_accuracy", metrics.get("citation_accuracy"), minimum=1.0)
        check("fallback_accuracy", metrics.get("fallback_accuracy"), minimum=0.8)
        check(
            "answer_keyword_coverage",
            metrics.get("answer_keyword_coverage"),
            minimum=0.6,
        )
        if settings.ragas_enabled:
            check(
                "ragas_faithfulness",
                metrics.get("ragas_faithfulness"),
                minimum=settings.ragas_min_faithfulness,
            )
            check(
                "ragas_answer_relevance",
                metrics.get("ragas_answer_relevance"),
                minimum=settings.ragas_min_answer_relevance,
            )
            check(
                "ragas_context_relevance",
                metrics.get("ragas_context_relevance"),
                minimum=settings.ragas_min_context_relevance,
            )
            check(
                "ragas_answer_correctness",
                metrics.get("ragas_answer_correctness"),
                minimum=settings.ragas_min_answer_correctness,
            )
            check(
                "ragas_metric_error_count",
                metrics.get("ragas_metric_error_count"),
                maximum=0.0,
            )
        return {
            "passed": all(item["passed"] for item in checks.values()),
            "checks": checks,
        }


def _resolve_code_commit() -> str:
    """优先读取部署注入的 CODE_COMMIT，再尝试读取本地 Git SHA。"""
    configured = os.getenv("CODE_COMMIT")
    if configured:
        return configured
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return "unknown"


def _ragas_retrieved_contexts(output: EvaluationOutput) -> list[str]:
    """按模型实际看到的来源结构构造 Ragas Context。

    只传 Child 正文会丢失标题和章节。例如正文只写“实验任务…”，标题写
    “美东环境资源调度”，回答引用“美东任务”时 Judge 会误判为无依据。
    """
    contexts: list[str] = []
    for item in output.retrieval.evidence:
        heading = (
            item.source.heading
            or " > ".join(item.source.section_path)
        )
        parts = [item.source.title]
        if heading and heading not in item.content:
            parts.append(heading)
        parts.append(" ".join(item.content.split()))
        contexts.append(" ".join(parts))
    return contexts
