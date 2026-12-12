"""离线验证 C3 解析、Chunk、质量门禁和 Embedding 基础组件。"""

import math

import pytest
from fastapi.testclient import TestClient

from app.ab_expert.ingestion.connectors.base import PermissionSnapshot, RawDocument
from app.ab_expert.ingestion.connectors.fake_cooper import FakeCooperConnector
from app.ab_expert.ingestion.embedding import DeterministicTestEmbeddingGateway
from app.ab_expert.ingestion.parent_child_chunker import ParentChildChunker
from app.ab_expert.ingestion.parser import AbDocumentParser
from app.ab_expert.ingestion.quality_gate import DocumentQualityGate
from app.ab_expert.ingestion.storage import LocalStorageService
from app.core.config import settings
from app.document_parsing.schemas import ParsedDocument, ParseStatus
from app.rag_inference import api as inference_api
from app.rag_inference.api import app as inference_app

MARKDOWN = """# 美东资源调度

美东环境的实验任务会进入统一资源队列。当实验规模较大时，任务可能等待资源释放。

## 排查步骤

请先检查资源池容量，再检查任务优先级和排队时间。若任务长时间等待，应转值班确认后台状态。

## 处理原则

回答只能基于 Cooper 文档中的排障说明，不能虚构实时资源余量。
"""


def build_parsed_document(tmp_path):
    """把 Markdown 示例写入临时文件并解析为统一文档结构。"""
    path = tmp_path / "scheduling.md"
    path.write_text(MARKDOWN, encoding="utf-8")
    return AbDocumentParser().parse(
        file_path=path,
        tenant_id="tenant-test",
        created_by="tester",
    )


def test_parser_and_quality_gate_accept_valid_markdown(tmp_path) -> None:
    parsed = build_parsed_document(tmp_path)
    result = DocumentQualityGate().check(parsed)

    assert parsed.title == "美东资源调度"
    assert parsed.elements
    assert result.ok is True
    assert result.metrics["element_count"] > 0


def test_parent_child_chunker_keeps_heading_context(tmp_path) -> None:
    parsed = build_parsed_document(tmp_path)
    chunker = ParentChildChunker(
        parent_min_tokens=10,
        parent_max_tokens=50,
        child_min_tokens=1,
        child_max_tokens=30,
        child_overlap_tokens=5,
    )

    result = chunker.split(parsed)

    assert result.parents
    assert result.children
    assert all("标题：" in child.content for child in result.children)
    assert all(0 <= child.parent_index < len(result.parents) for child in result.children)


def test_quality_gate_rejects_failed_parse() -> None:
    parsed = ParsedDocument(
        document_id="broken",
        title="broken",
        source_path="/tmp/broken.md",
        file_name="broken.md",
        file_type=".md",
        text="",
        elements=[],
        status=ParseStatus.FAILED,
    )

    result = DocumentQualityGate().check(parsed)

    assert result.ok is False
    assert result.error_code == "PARSE_FAILED"


@pytest.mark.asyncio
async def test_fake_connector_and_local_storage(tmp_path) -> None:
    document = RawDocument(
        source_id="source-1",
        source_version="v1",
        title="AB 文档",
        content=MARKDOWN.encode(),
        file_type=".md",
        permissions=PermissionSnapshot(
            principals=(("group", "ab_platform", "read"),)
        ),
    )
    connector = FakeCooperConnector([document])
    page = await connector.list_changes(cursor=None, limit=10)
    fetched = await connector.fetch_document(
        source_id="source-1",
        source_version="v1",
    )
    storage = LocalStorageService(tmp_path / "storage")
    object_key = await storage.put_document(
        tenant_id="tenant-test",
        source_type="cooper",
        source_id=fetched.source_id,
        source_version=fetched.source_version,
        file_type=fetched.file_type,
        content=fetched.content,
    )

    assert page.changes[0].source_id == "source-1"
    assert page.next_cursor is None
    assert await storage.read_document(object_key) == fetched.content

    with pytest.raises(ValueError, match="object_key"):
        await storage.read_document("../outside.md")


@pytest.mark.asyncio
async def test_deterministic_embedding_has_configured_dimension() -> None:
    gateway = DeterministicTestEmbeddingGateway(dimension=128)
    batch = await gateway.embed_documents(["资源调度", "资源调度"])

    assert batch.dimension == 128
    assert batch.vectors[0] == batch.vectors[1]
    assert math.isclose(
        sum(value * value for value in batch.vectors[0]),
        1.0,
        rel_tol=1e-6,
    )


def test_inference_health_does_not_load_model_weights() -> None:
    with TestClient(inference_app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_inference_embed_and_rerank_contracts(monkeypatch) -> None:
    """用 Fake 模型输出验证推理 API 契约，不下载真实权重。"""
    vector = [0.0] * settings.embedding_dimension
    vector[0] = 1.0
    monkeypatch.setattr(
        inference_api.embedding_model,
        "embed",
        lambda texts: [vector for _ in texts],
    )
    monkeypatch.setattr(
        inference_api.reranker_model,
        "rerank",
        lambda **kwargs: [(1, 0.9), (0, 0.2)][: kwargs.get("top_n") or 2],
    )

    with TestClient(inference_app) as client:
        embed_response = client.post(
            "/embed",
            json={
                "texts": ["资源调度"],
                "profile": settings.embedding_profile,
            },
        )
        rerank_response = client.post(
            "/rerank",
            json={
                "query": "资源调度",
                "passages": ["无关内容", "资源调度说明"],
                "top_n": 1,
            },
        )

    assert embed_response.status_code == 200
    assert embed_response.json()["dimension"] == settings.embedding_dimension
    assert rerank_response.status_code == 200
    assert rerank_response.json()["results"][0]["index"] == 1
