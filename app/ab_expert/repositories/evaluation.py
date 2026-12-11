"""Ragas 数据集、评估运行、逐题结果和报告的 Repository。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.ab_expert.repositories.base import SqlAlchemyRepository
from app.models.ab_expert.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationReport,
    EvaluationResult,
    EvaluationRun,
)


class EvaluationRepository(SqlAlchemyRepository):
    async def create_dataset(
        self,
        *,
        tenant_id: str,
        name: str,
        version: str,
        source: str | None = None,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> EvaluationDataset:
        dataset = EvaluationDataset(
            tenant_id=tenant_id,
            name=name,
            version=version,
            source=source,
            description=description,
            metadata_json=metadata or {},
        )
        self.session.add(dataset)
        await self.session.flush()
        return dataset

    async def get_dataset(
        self,
        *,
        tenant_id: str,
        dataset_id: UUID,
    ) -> EvaluationDataset | None:
        return await self.session.scalar(
            select(EvaluationDataset).where(
                EvaluationDataset.tenant_id == tenant_id,
                EvaluationDataset.id == dataset_id,
            )
        )

    async def add_case(
        self,
        *,
        tenant_id: str,
        dataset_id: UUID,
        case_key: str,
        question: str,
        expected_answer: str | None = None,
        expected_source_ids: list[str] | None = None,
        expected_chunk_ids: list[UUID] | None = None,
        required_keywords: list[str] | None = None,
        should_abstain: bool = False,
        should_transfer: bool = False,
        metadata_filter: dict[str, Any] | None = None,
    ) -> EvaluationCase:
        case = EvaluationCase(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            case_key=case_key,
            question=question,
            expected_answer=expected_answer,
            expected_source_ids=expected_source_ids or [],
            expected_chunk_ids=expected_chunk_ids or [],
            required_keywords=required_keywords or [],
            should_abstain=should_abstain,
            should_transfer=should_transfer,
            metadata_filter=metadata_filter or {},
        )
        self.session.add(case)
        await self.session.flush()
        return case

    async def create_run(
        self,
        *,
        tenant_id: str,
        dataset_id: UUID,
        embedding_profile: str,
        code_commit: str | None = None,
        reranker_profile: str | None = None,
        llm_model: str | None = None,
        prompt_version: str | None = None,
        retrieval_config: dict[str, Any] | None = None,
    ) -> EvaluationRun:
        run = EvaluationRun(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            status="pending",
            code_commit=code_commit,
            embedding_profile=embedding_profile,
            reranker_profile=reranker_profile,
            llm_model=llm_model,
            prompt_version=prompt_version,
            retrieval_config=retrieval_config or {},
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def add_result(
        self,
        *,
        tenant_id: str,
        run_id: UUID,
        case_id: UUID,
        answer: str | None,
        context: str | None,
        sources: list[dict[str, Any]],
        retrieval_metrics: dict[str, Any],
        generation_metrics: dict[str, Any],
        error_reason: str | None = None,
    ) -> EvaluationResult:
        result = EvaluationResult(
            tenant_id=tenant_id,
            run_id=run_id,
            case_id=case_id,
            answer=answer,
            context=context,
            sources=sources,
            retrieval_metrics=retrieval_metrics,
            generation_metrics=generation_metrics,
            error_reason=error_reason,
        )
        self.session.add(result)
        await self.session.flush()
        return result

    async def add_report(
        self,
        *,
        tenant_id: str,
        run_id: UUID,
        status: str,
        metrics: dict[str, Any],
        gates: dict[str, Any],
        report: dict[str, Any],
    ) -> EvaluationReport:
        item = EvaluationReport(
            tenant_id=tenant_id,
            run_id=run_id,
            status=status,
            metrics=metrics,
            gates=gates,
            report=report,
        )
        self.session.add(item)
        await self.session.flush()
        return item
