"""Ragas 0.4.4 LLM Judge 适配器。

Ragas 只在离线评估中运行，不进入在线问答链路。Faithfulness、Answer
Relevancy、Context Relevance 和 Answer Correctness 是模型辅助指标；ACL、
版本、引用真实性和转人工是否正确仍由自建确定性规则检查。
"""

from __future__ import annotations

import logging
from typing import Protocol

import httpx
from langchain_core.embeddings import Embeddings

from app.core.config import settings

logger = logging.getLogger(__name__)


class RagasScorer(Protocol):
    """供评估 Runner 调用的 Ragas 评分协议。"""

    async def score_case(
        self,
        *,
        question: str,
        answer: str,
        contexts: list[str],
        reference: str | None,
    ) -> dict[str, float]:
        """返回以 ragas_ 开头的指标。"""


class HttpBgeM3Embeddings(Embeddings):
    """把现有 RAG Inference `/embed` 适配成 LangChain Embeddings。

    Ragas 的 Answer Relevancy 和 Answer Correctness 需要 Embedding。复用线上
    BGE-M3 Profile，避免 Judge 使用另一套语义空间导致指标不可比较。
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        profile: str | None = None,
    ):
        self.base_url = (base_url or settings.embedding_api_url).rstrip("/")
        self.profile = profile or settings.embedding_profile

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """同步批量 Embedding。"""
        with httpx.Client(
            timeout=settings.embedding_timeout_seconds,
            trust_env=False,
        ) as client:
            response = client.post(
                f"{self.base_url}/embed",
                json={"texts": texts, "profile": self.profile},
            )
            response.raise_for_status()
            return response.json()["vectors"]

    def embed_query(self, text: str) -> list[float]:
        """同步单条 Embedding。"""
        return self.embed_documents([text])[0]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        """异步批量 Embedding，供 Ragas 指标直接 await。"""
        async with httpx.AsyncClient(
            timeout=settings.embedding_timeout_seconds,
            trust_env=False,
        ) as client:
            response = await client.post(
                f"{self.base_url}/embed",
                json={"texts": texts, "profile": self.profile},
            )
            response.raise_for_status()
            return response.json()["vectors"]

    async def aembed_query(self, text: str) -> list[float]:
        """异步单条 Embedding。"""
        vectors = await self.aembed_documents([text])
        return vectors[0]


class RagasJudge:
    """使用 Ragas 官方指标类执行单题异步评分。"""

    def __init__(self, *, llm, embeddings):
        from ragas.metrics.collections import (
            AnswerCorrectness,
            AnswerRelevancy,
            ContextRelevance,
            Faithfulness,
        )

        self.faithfulness = Faithfulness(llm)
        self.answer_relevancy = AnswerRelevancy(llm, embeddings)
        self.context_relevance = ContextRelevance(llm)
        self.answer_correctness = AnswerCorrectness(llm, embeddings)

    @classmethod
    def create(cls) -> RagasJudge | None:
        """按配置创建 Judge；未启用或依赖失败时返回 None。"""
        if not settings.ragas_enabled:
            return None
        try:
            from openai import AsyncOpenAI
            from ragas.llms import llm_factory

            api_key, base_url = _llm_credentials()
            client = AsyncOpenAI(api_key=api_key, base_url=base_url)
            llm = llm_factory(
                model=settings.default_model,
                provider="openai",
                client=client,
                temperature=0,
            )
            embeddings = _build_modern_ragas_embeddings()
            return cls(llm=llm, embeddings=embeddings)
        except Exception:
            logger.warning("Ragas judge initialization failed", exc_info=True)
            return None

    async def score_case(
        self,
        *,
        question: str,
        answer: str,
        contexts: list[str],
        reference: str | None,
    ) -> dict[str, float]:
        """执行 Ragas 指标；单个指标失败不会终止整次评估。"""
        scores: dict[str, float] = {}
        failures: list[str] = []
        try:
            result = await self.faithfulness.ascore(
                user_input=question,
                response=answer,
                retrieved_contexts=contexts,
            )
            scores["ragas_faithfulness"] = float(result.value)
        except Exception as exc:
            failures.append("faithfulness")
            _log_metric_failure("faithfulness", exc)

        try:
            result = await self.answer_relevancy.ascore(
                user_input=question,
                response=answer,
            )
            scores["ragas_answer_relevance"] = float(result.value)
        except Exception as exc:
            failures.append("answer_relevance")
            _log_metric_failure("answer_relevance", exc)

        try:
            result = await self.context_relevance.ascore(
                user_input=question,
                retrieved_contexts=contexts,
            )
            scores["ragas_context_relevance"] = float(result.value)
        except Exception as exc:
            failures.append("context_relevance")
            _log_metric_failure("context_relevance", exc)

        if reference:
            try:
                result = await self.answer_correctness.ascore(
                    user_input=question,
                    response=answer,
                    reference=reference,
                )
                scores["ragas_answer_correctness"] = float(result.value)
            except Exception as exc:
                failures.append("answer_correctness")
                _log_metric_failure("answer_correctness", exc)

        scores["ragas_metric_error_count"] = float(len(failures))
        return scores


def _llm_credentials() -> tuple[str, str]:
    """从统一模型配置中取得 OpenAI 兼容 Judge 凭据。"""
    provider = settings.default_llm_provider
    if provider == "deepseek":
        return settings.deepseek_api_key, settings.deepseek_base_url
    if provider == "qwen":
        return settings.dashscope_api_key, settings.qwen_base_url
    if provider == "openai":
        return settings.openai_api_key, settings.openai_base_url
    raise ValueError(f"Ragas 不支持的 Judge Provider：{provider}")


def _build_modern_ragas_embeddings():
    """构造 Ragas 0.4 collections 要求的现代 Embedding 接口。

    ``ragas.metrics.collections`` 会拒绝旧 LangchainEmbeddingsWrapper，因此
    这里单独实现 BaseRagasEmbedding。底层仍复用 BGE-M3 RAG Inference，
    保证 Judge 和线上检索处于同一 Embedding Profile。
    """
    from ragas.embeddings import BaseRagasEmbedding

    http_embeddings = HttpBgeM3Embeddings()

    class ModernHttpBgeM3Embeddings(BaseRagasEmbedding):
        """把 BGE-M3 HTTP 服务适配为 Ragas 现代 Embedding。"""

        def embed_text(self, text: str, **kwargs) -> list[float]:
            """同步单条向量化。"""
            return http_embeddings.embed_query(text)

        async def aembed_text(self, text: str, **kwargs) -> list[float]:
            """异步单条向量化。"""
            return await http_embeddings.aembed_query(text)

        def embed_texts(self, texts: list[str], **kwargs) -> list[list[float]]:
            """同步批量向量化。"""
            return http_embeddings.embed_documents(texts)

        async def aembed_texts(
            self,
            texts: list[str],
            **kwargs,
        ) -> list[list[float]]:
            """异步批量向量化。"""
            return await http_embeddings.aembed_documents(texts)

    return ModernHttpBgeM3Embeddings()


def _log_metric_failure(metric_name: str, error: Exception) -> None:
    """只记录指标名和异常类型，避免把评估原文写进普通日志。"""
    logger.warning(
        "Ragas metric %s failed with %s",
        metric_name,
        type(error).__name__,
    )
