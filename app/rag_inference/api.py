"""独立运行的 RAG Embedding 与 Reranker HTTP 推理服务。"""

import asyncio

from fastapi import FastAPI, HTTPException

from app.core.config import settings
from app.rag_inference.models import BgeM3EmbeddingModel, BgeRerankerModel
from app.rag_inference.schemas import (
    EmbedRequest,
    EmbedResponse,
    RerankItem,
    RerankRequest,
    RerankResponse,
)

app = FastAPI(
    title="AB Expert RAG Inference",
    version=settings.app_version,
)
embedding_model = BgeM3EmbeddingModel()
reranker_model = BgeRerankerModel()


@app.get("/health")
async def health() -> dict:
    """返回不触发模型加载的轻量健康状态。"""
    return {
        "status": "ok",
        "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model,
    }


@app.post("/embed", response_model=EmbedResponse)
async def embed(request: EmbedRequest) -> EmbedResponse:
    """生成与当前 Embedding Profile 一致的批量 Dense Vector。"""
    if request.profile != settings.embedding_profile:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Embedding Profile 与推理服务配置不一致",
                "expected": settings.embedding_profile,
                "actual": request.profile,
            },
        )
    try:
        # 模型推理是同步 CPU/GPU 操作，放到线程中避免阻塞 FastAPI 事件循环。
        vectors = await asyncio.to_thread(
            embedding_model.embed,
            request.texts,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Embedding 模型调用失败：{exc}",
        ) from exc

    dimension = len(vectors[0]) if vectors else settings.embedding_dimension
    if dimension != settings.embedding_dimension:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "模型输出维度与配置不一致",
                "expected": settings.embedding_dimension,
                "actual": dimension,
            },
        )
    return EmbedResponse(
        vectors=vectors,
        model=settings.embedding_model,
        model_revision=settings.embedding_model_revision,
        profile=settings.embedding_profile,
        dimension=dimension,
    )


@app.post("/rerank", response_model=RerankResponse)
async def rerank(request: RerankRequest) -> RerankResponse:
    """对 Query 与候选段落进行 Cross Encoder 重排。"""
    try:
        ranked = await asyncio.to_thread(
            reranker_model.rerank,
            query=request.query,
            passages=request.passages,
            top_n=request.top_n,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Reranker 模型调用失败：{exc}",
        ) from exc

    return RerankResponse(
        results=[
            RerankItem(index=index, score=score)
            for index, score in ranked
        ],
        model=settings.reranker_model,
        model_revision=settings.reranker_model_revision,
    )
