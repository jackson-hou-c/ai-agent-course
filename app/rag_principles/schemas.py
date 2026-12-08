from dataclasses import dataclass, field
from typing import Any

# @dataclass 是 Python 标准库 dataclasses 提供的装饰器。它会在类定义时读取字段和类型注解，自动生成常用的“样板方法”，主要作用是让类更适合承载数据。
@dataclass
class RawDocument:
    document_id: str
    title: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChunkDocument:
    chunk_id: str
    document_id: str
    title: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class EmbeddedChunk:
    chunk: ChunkDocument
    embedding: list[float]


@dataclass
class RetrievedChunk:
    chunk: ChunkDocument
    score: float


@dataclass
class RAGAnswer:
    question: str
    answer: str
    retrieved_chunks: list[RetrievedChunk]
    context: str