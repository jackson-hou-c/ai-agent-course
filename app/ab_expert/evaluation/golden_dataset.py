"""加载固定版本的 AB 实验小专家 Golden Dataset。

数据集文件随代码版本管理，加载时计算 SHA-256。评估报告保存该哈希，
用来证明两次运行使用了完全相同的问题、参考答案和边界条件。
"""

import hashlib
import json
from pathlib import Path

from app.ab_expert.evaluation.schemas import GoldenDataset

DEFAULT_DATASET_PATH = (
    Path(__file__).parent / "datasets" / "ab_expert_golden_v1.json"
)


def load_golden_dataset(path: Path | None = None) -> GoldenDataset:
    """读取 JSON 数据集并附上文件内容哈希。"""
    dataset_path = path or DEFAULT_DATASET_PATH
    raw = dataset_path.read_bytes()
    payload = json.loads(raw)
    dataset = GoldenDataset.model_validate(payload)
    return dataset.model_copy(
        update={"sha256": hashlib.sha256(raw).hexdigest()}
    )
