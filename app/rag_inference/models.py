"""基于 FlagEmbedding 的 BGE-M3 和 BGE Reranker 模型封装。"""

from threading import Lock
from typing import Any

from app.core.config import settings


class BgeM3EmbeddingModel:
    """懒加载 BGE-M3 Dense Embedding 模型。

    模型只在第一次请求时加载，避免容器启动阶段占用过多内存。
    Lock 用于防止并发首批请求重复加载同一份权重。
    """

    def __init__(self):
        self._model: Any = None
        self._lock = Lock()

    @property
    def model(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from FlagEmbedding import BGEM3FlagModel

                    self._model = BGEM3FlagModel(
                        settings.embedding_model,
                        use_fp16=settings.inference_use_fp16,
                        device=settings.inference_device,
                    )
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        """生成归一化 Dense Vector。"""
        output = self.model.encode(
            texts,
            batch_size=settings.embedding_batch_size,
            max_length=2048,
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        dense_vectors = output["dense_vecs"]
        return dense_vectors.tolist()


class BgeRerankerModel:
    """懒加载 BGE Reranker Cross Encoder 模型。"""

    def __init__(self):
        self._model: Any = None
        self._lock = Lock()

    @property
    def model(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from FlagEmbedding import FlagReranker

                    self._model = FlagReranker(
                        settings.reranker_model,
                        use_fp16=settings.inference_use_fp16,
                        device=settings.inference_device,
                    )
        return self._model

    def rerank(
        self,
        *,
        query: str,
        passages: list[str],
        top_n: int | None,
    ) -> list[tuple[int, float]]:
        """计算 (query, passage) Cross Encoder 分数并排序。"""
        pairs = [[query, passage] for passage in passages]
        raw_scores = self.model.compute_score(pairs, normalize=True)

        if isinstance(raw_scores, (float, int)):
            scores = [float(raw_scores)]
        else:
            scores = [float(score) for score in raw_scores]

        ranked = sorted(
            enumerate(scores),
            key=lambda item: item[1],
            reverse=True,
        )
        return ranked[:top_n] if top_n else ranked
