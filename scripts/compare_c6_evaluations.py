"""读取两个 C6 Evaluation Run，并比较指标、配置和数据集版本。

示例：

    uv run python -m scripts.compare_c6_evaluations \
      <baseline_run_id> <candidate_run_id>
"""

import argparse
import asyncio
import json
from uuid import UUID

from app.ab_expert.evaluation.comparison import compare_evaluation_reports
from app.ab_expert.repositories import EvaluationRepository
from app.core.config import settings
from app.db.session import AsyncSessionLocal


async def main() -> None:
    """按命令行顺序读取报告，第一份作为基线。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("run_ids", nargs="+", help="至少两个评估 run_id")
    args = parser.parse_args()
    if len(args.run_ids) < 2:
        parser.error("至少提供两个 run_id")

    reports = []
    async with AsyncSessionLocal() as session:
        repository = EvaluationRepository(session)
        for raw_run_id in args.run_ids:
            run_id = UUID(raw_run_id)
            run = await repository.get_run(
                tenant_id=settings.ab_expert_tenant_id,
                run_id=run_id,
            )
            report_model = await repository.get_report(
                tenant_id=settings.ab_expert_tenant_id,
                run_id=run_id,
            )
            if run is None or report_model is None:
                raise SystemExit(f"评估运行或报告不存在：{run_id}")
            reports.append(
                {
                    "run_id": str(run.id),
                    "strategy": run.retrieval_config.get("strategy"),
                    "dataset": report_model.report.get("dataset"),
                    "metrics": report_model.metrics,
                }
            )

    print(
        json.dumps(
            compare_evaluation_reports(reports),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
