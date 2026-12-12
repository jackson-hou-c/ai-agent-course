"""RAG Inference 服务请求和响应模型。"""

from pydantic import BaseModel, Field


class EmbedRequest(BaseModel):
    """批量文档或 Query 向量化请求。"""

    texts: list[str] = Field(..., min_length=1)
    profile: str = Field(default="bge_m3_dense_v1")


class EmbedResponse(BaseModel):
    """批量向量化响应，包含用于索引对账的模型元数据。"""

    vectors: list[list[float]]
    model: str
    model_revision: str
    profile: str
    dimension: int


class RerankRequest(BaseModel):
    """Cross Encoder 重排请求。"""

    query: str = Field(..., min_length=1)
    passages: list[str] = Field(..., min_length=1)
    top_n: int | None = Field(default=None, ge=1)


class RerankItem(BaseModel):
    """单条候选的重排分数。"""

    index: int
    score: float


class RerankResponse(BaseModel):
    """按分数倒序返回的候选排名。"""

    results: list[RerankItem]
    model: str
    model_revision: str
