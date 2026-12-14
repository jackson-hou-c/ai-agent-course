"""Ragas 数据集、评估运行、逐题结果和报告的 Repository。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update

from app.ab_expert.repositories.base import SqlAlchemyRepository
from app.models.ab_expert.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationReport,
    EvaluationResult,
    EvaluationRun,
)


class EvaluationRepository(SqlAlchemyRepository):
    async def get_or_create_dataset(
        self,
        *,
        tenant_id: str,
        name: str,
        version: str,
        source: str | None = None,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[EvaluationDataset, bool]:
        """按 tenant/name/version 获取固定数据集，不存在时创建。"""
        existing = await self.session.scalar(
            select(EvaluationDataset).where(
                EvaluationDataset.tenant_id == tenant_id,
                EvaluationDataset.name == name,
                EvaluationDataset.version == version,
            )
        )
        if existing is not None:
            existing_hash = existing.metadata_json.get("sha256")
            requested_hash = (metadata or {}).get("sha256")
            if (
                existing_hash
                and requested_hash
                and existing_hash != requested_hash
            ):
                raise ValueError(
                    "相同数据集版本的内容哈希发生变化，请升级 version"
                )
            return existing, False
        dataset = await self.create_dataset(
            tenant_id=tenant_id,
            name=name,
            version=version,
            source=source,
            description=description,
            metadata=metadata,
        )
        return dataset, True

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

    async def get_or_create_case(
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
    ) -> tuple[EvaluationCase, bool]:
        """按 dataset/case_key 幂等写入 Golden Case。"""
        existing = await self.session.scalar(
            select(EvaluationCase).where(
                EvaluationCase.dataset_id == dataset_id,
                EvaluationCase.case_key == case_key,
            )
        )
        if existing is not None:
            return existing, False
        case = await self.add_case(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            case_key=case_key,
            question=question,
            expected_answer=expected_answer,
            expected_source_ids=expected_source_ids,
            expected_chunk_ids=expected_chunk_ids,
            required_keywords=required_keywords,
            should_abstain=should_abstain,
            should_transfer=should_transfer,
            metadata_filter=metadata_filter,
        )
        return case, True

    async def list_cases(
        self,
        *,
        tenant_id: str,
        dataset_id: UUID,
    ) -> list[EvaluationCase]:
        """按稳定 case_key 排序读取数据集。"""
        items = await self.session.scalars(
            select(EvaluationCase)
            .where(
                EvaluationCase.tenant_id == tenant_id,
                EvaluationCase.dataset_id == dataset_id,
            )
            .order_by(EvaluationCase.case_key)
        )
        return list(items)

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

    async def get_run(
        self,
        *,
        tenant_id: str,
        run_id: UUID,
    ) -> EvaluationRun | None:
        """按租户读取评估运行。"""
        return await self.session.scalar(
            select(EvaluationRun).where(
                EvaluationRun.tenant_id == tenant_id,
                EvaluationRun.id == run_id,
            )
        )

    async def mark_run_running(self, *, run_id: UUID) -> None:
        """记录评估实际开始执行。"""
        await self.session.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == run_id)
            .values(status="running", started_at=datetime.now(UTC))
        )

    async def finish_run(
        self,
        *,
        run_id: UUID,
        status: str,
        summary: dict[str, Any],
    ) -> None:
        """保存最终状态、聚合指标和结束时间。"""
        await self.session.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == run_id)
            .values(
                status=status,
                summary=summary,
                finished_at=datetime.now(UTC),
            )
        )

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

    async def list_results(
        self,
        *,
        tenant_id: str,
        run_id: UUID,
    ) -> list[EvaluationResult]:
        """读取一次评估的全部逐题结果。"""
        items = await self.session.scalars(
            select(EvaluationResult)
            .where(
                EvaluationResult.tenant_id == tenant_id,
                EvaluationResult.run_id == run_id,
            )
            .order_by(EvaluationResult.created_at)
        )
        return list(items)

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

    async def get_report(
        self,
        *,
        tenant_id: str,
        run_id: UUID,
    ) -> EvaluationReport | None:
        """读取评估报告。"""
        return await self.session.scalar(
            select(EvaluationReport).where(
                EvaluationReport.tenant_id == tenant_id,
                EvaluationReport.run_id == run_id,
            )
        )
