"""比较两次 C6 评估运行的指标和配置。"""

from typing import Any


def compare_evaluation_reports(
    reports: list[dict[str, Any]],
) -> dict[str, Any]:
    """以第一份报告为基线，输出各指标绝对值和差值。

    reports 中每项至少包含 strategy、metrics 和 dataset。比较只针对数值指标，
    不把 LLM Judge 分数解释为线上收益。
    """
    if len(reports) < 2:
        raise ValueError("至少需要两份评估报告才能比较")

    baseline = reports[0]
    baseline_metrics = baseline.get("metrics", {})
    comparisons = []
    for report in reports:
        metrics = report.get("metrics", {})
        deltas = {
            key: value - baseline_metrics[key]
            for key, value in metrics.items()
            if key in baseline_metrics
            and isinstance(value, (int, float))
            and isinstance(baseline_metrics[key], (int, float))
        }
        comparisons.append(
            {
                "run_id": report.get("run_id"),
                "strategy": report.get("strategy"),
                "dataset": report.get("dataset"),
                "metrics": metrics,
                "delta_vs_baseline": deltas,
            }
        )

    return {
        "baseline_run_id": baseline.get("run_id"),
        "baseline_strategy": baseline.get("strategy"),
        "comparisons": comparisons,
    }
