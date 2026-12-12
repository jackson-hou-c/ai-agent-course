"""登记一份 C3 演示文档，并投递给真实 Celery Ingestion Worker。

该脚本用于验证测试环境中的真实调用链：

    Fake Cooper → PostgreSQL pending 文档 → Celery
    → Worker → /embed → BGE-M3 → pgvector + Elasticsearch

脚本只负责登记和投递，不在脚本进程内执行 Embedding。请先启动
RAG Inference 服务和 Celery Worker。
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from uuid import uuid4

from app.ab_expert.ingestion.connectors.base import PermissionSnapshot, RawDocument
from app.ab_expert.ingestion.connectors.fake_cooper import FakeCooperConnector
from app.ab_expert.ingestion.parser import AbDocumentParser
from app.ab_expert.ingestion.service import KnowledgeIngestionService
from app.ab_expert.ingestion.storage import LocalStorageService
from app.ab_expert.tasks.ingestion_tasks import process_knowledge_document
from app.core.config import settings
from app.db.session import AsyncSessionLocal

DEMO_MARKDOWN = """# 美东环境资源调度 Worker 验证

本段文档用于验证 Celery Worker 调用独立 RAG Inference 服务生成 BGE-M3 向量。

## 调度排查

实验任务长时间等待时，应检查资源池容量、任务优先级和后台调度状态。

## 处理边界

如果文档无法确认实时状态，应转当前值班人员处理，不能虚构资源余量。
"""


async def register_document(source_version: str) -> str:
    """登记新版本并返回 document_id，不执行解析和模型调用。"""
    raw_document = RawDocument(
        source_id="demo-c3-worker",
        source_version=source_version,
        title="美东环境资源调度 Worker 验证",
        content=DEMO_MARKDOWN.encode(),
        file_type=".md",
        source_uri="https://cooper.example/demo/ab-worker-embedding",
        directory_id="ab_platform",
        doc_type="troubleshooting",
        source_updated_at=datetime.now(UTC),
        permissions=PermissionSnapshot(
            principals=(("group", "ab_platform", "read"),)
        ),
    )
    connector = FakeCooperConnector([raw_document])

    async with AsyncSessionLocal() as session:
        service = KnowledgeIngestionService(
            session,
            connector=connector,
            storage=LocalStorageService(),
            parser=AbDocumentParser(docling_enabled=False),
        )
        try:
            result = await service.sync_once(
                tenant_id=settings.ab_expert_tenant_id,
                created_by="c3-worker-demo",
            )
            return str(result.document_ids[0])
        finally:
            await service.close()


async def main() -> None:
    """登记文档并通过 Celery `delay` 投递真实 Worker 任务。"""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--version",
        default=f"worker-{uuid4().hex[:8]}",
        help="演示文档版本，默认生成唯一版本",
    )
    args = parser.parse_args()

    document_id = await register_document(args.version)
    task = process_knowledge_document.delay(
        document_id=document_id,
        tenant_id=settings.ab_expert_tenant_id,
    )

    print(
        json.dumps(
            {
                "document_id": document_id,
                "source_version": args.version,
                "task_id": task.id,
                "embedding_api_url": settings.embedding_api_url,
                "queue": "ingestion",
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
