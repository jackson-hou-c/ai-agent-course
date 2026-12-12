"""入库阶段使用的 Embedding 网关。"""

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import settings


@dataclass(frozen=True)
class EmbeddingBatch:
    """批量 Embedding 返回结果及模型元数据。"""

    vectors: list[list[float]]
    model: str
    model_revision: str
    profile: str
    dimension: int


class EmbeddingGateway(Protocol):
    """文档和 Query 共用的 Embedding 抽象。"""

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch:
        """请求 Embedding 后端批量生成文档向量。"""

    async def embed_query(self, text: str) -> list[float]:
        """请求 Embedding 后端生成 Query 向量。"""


class HttpEmbeddingGateway:
    """通过独立 RAG Inference 服务请求 BGE-M3 向量化。

    业务 Worker 不直接加载 Torch/FlagEmbedding，避免模型依赖和显存占用
    扩散到 API 或普通 Celery 进程。

    本类中的 embed_documents 是“向量化请求”的客户端方法：
    它负责 HTTP 调用、反序列化和结果校验，实际模型推理发生在
    /embed 接口内部的 BgeM3EmbeddingModel 中。
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        profile: str | None = None,
    ):
        self.base_url = (base_url or settings.embedding_api_url).rstrip("/")
        self.timeout_seconds = (
            timeout_seconds or settings.embedding_timeout_seconds
        )
        self.profile = profile or settings.embedding_profile

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch:
        """调用 Inference `/embed` 接口完成批量向量化并校验维度。"""
        if not texts:
            return EmbeddingBatch(
                vectors=[],
                model=settings.embedding_model,
                model_revision=settings.embedding_model_revision,
                profile=self.profile,
                dimension=settings.embedding_dimension,
            )

        # 内部推理地址不应被系统 HTTP_PROXY 接管，避免 localhost 或内网
        # 服务被错误转发到代理并得到 502。
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            trust_env=False,
        ) as client:
            response = await client.post(
                f"{self.base_url}/embed",
                json={
                    "texts": texts,
                    "profile": self.profile,
                },
            )
            response.raise_for_status()
            payload = response.json()

        batch = EmbeddingBatch(
            vectors=payload["vectors"],
            model=payload["model"],
            model_revision=payload.get("model_revision", ""),
            profile=payload["profile"],
            dimension=payload["dimension"],
        )
        self._validate(batch=batch, expected_count=len(texts))
        return batch

    async def embed_query(self, text: str) -> list[float]:
        batch = await self.embed_documents([text])
        return batch.vectors[0]

    def _validate(self, *, batch: EmbeddingBatch, expected_count: int) -> None:
        if len(batch.vectors) != expected_count:
            raise RuntimeError("Embedding 服务返回数量与请求不一致")
        if batch.dimension != settings.embedding_dimension:
            raise RuntimeError(
                "Embedding 维度与当前 Profile 不一致："
                f"expected={settings.embedding_dimension}, actual={batch.dimension}"
            )
        for vector in batch.vectors:
            if len(vector) != batch.dimension:
                raise RuntimeError("Embedding 向量维度不一致")
            if not all(math.isfinite(value) for value in vector):
                raise RuntimeError("Embedding 向量包含非有限数值")


class DeterministicTestEmbeddingGateway:
    """离线测试用确定性向量生成器。

    该实现只用于单元和集成测试，不进入生产配置。它保留中文关键词和
    字符特征，使相同文本生成相同向量，相似文本存在基础重合。
    """

    def __init__(
        self,
        *,
        model: str = "test-deterministic-embedding",
        revision: str = "test-v1",
        profile: str = "test_dense_v1",
        dimension: int | None = None,
    ):
        self.model = model
        self.revision = revision
        self.profile = profile
        self.dimension = dimension or settings.embedding_dimension

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch:
        vectors = [self._embed(text) for text in texts]
        return EmbeddingBatch(
            vectors=vectors,
            model=self.model,
            model_revision=self.revision,
            profile=self.profile,
            dimension=self.dimension,
        )

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        tokens = re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+", text.lower())
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:8], "big") % self.dimension
            vector[index] += 1.0

        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]
