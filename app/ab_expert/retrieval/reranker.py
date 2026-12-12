"""BGE Reranker 客户端和确定性测试实现。"""

import math
import re
from dataclasses import replace
from typing import Protocol

import httpx

from app.ab_expert.retrieval.schemas import Candidate
from app.core.config import settings


class RerankerGateway(Protocol):
    """对 RRF 候选重新评分和排序的协议。"""

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[Candidate],
        top_n: int,
    ) -> list[Candidate]:
        """返回带 rerank_score 和 rerank_rank 的候选。"""


class HttpRerankerGateway:
    """调用独立 RAG Inference `/rerank` 接口。

    Reranker 模型和 BGE-M3 一样运行在推理服务中，检索 API 只发送 Query
    与候选文本，不直接加载 Cross Encoder。
    """

    def __init__(self, *, base_url: str | None = None):
        self.base_url = (base_url or settings.reranker_api_url).rstrip("/")

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[Candidate],
        top_n: int,
    ) -> list[Candidate]:
        if not candidates:
            return []

        async with httpx.AsyncClient(
            timeout=settings.reranker_timeout_seconds,
            trust_env=False,
        ) as client:
            response = await client.post(
                f"{self.base_url}/rerank",
                json={
                    "query": query,
                    "passages": [candidate.content for candidate in candidates],
                    "top_n": top_n,
                },
            )
            response.raise_for_status()
            payload = response.json()

        reranked: list[Candidate] = []
        for rerank_rank, item in enumerate(payload["results"], start=1):
            source_index = int(item["index"])
            if source_index < 0 or source_index >= len(candidates):
                continue
            reranked.append(
                replace(
                    candidates[source_index],
                    rerank_score=float(item["score"]),
                    rerank_rank=rerank_rank,
                )
            )
        return reranked


class DeterministicTestReranker:
    """离线测试用词项覆盖率重排器。

    仅用于验证 RRF 到 Rerank 的接口，不模拟 BGE Reranker 的真实效果。
    """

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[Candidate],
        top_n: int,
    ) -> list[Candidate]:
        query_terms = set(self._terms(query))
        scored: list[Candidate] = []

        for candidate in candidates:
            content_terms = set(self._terms(candidate.content))
            overlap = len(query_terms & content_terms)
            score = overlap / math.sqrt(max(len(query_terms), 1)) if query_terms else 0.0
            scored.append(replace(candidate, rerank_score=score))

        scored.sort(
            key=lambda item: (item.rerank_score or 0.0, item.rrf_score),
            reverse=True,
        )
        return [
            replace(item, rerank_rank=rank)
            for rank, item in enumerate(scored[:top_n], start=1)
        ]

    def _terms(self, text: str) -> list[str]:
        return re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+", text.lower())
