"""本地执行一次 C5 Inbound 全流程演示。

链路：

    Webhook ACK 登记
    → LangGraph 路由
    → 单个 Knowledge Agent（确定性替代）
    → C4 Hybrid Retrieval
    → Answer + Citation Validation
    → Fake DChat 发送
    → Query Log、qa_turn 和工单落库

使用确定性 Embedding、Reranker 和 Fake DChat，不调用真实 LLM/DChat。
"""

import asyncio
import json
from uuid import uuid4

from app.ab_expert.agent.answer import (
    CitationValidator,
    DeterministicAnswerGenerator,
)
from app.ab_expert.agent.knowledge_agent import DeterministicKnowledgeAgent
from app.ab_expert.graph.builder import GraphDependencies, build_expert_graph
from app.ab_expert.ingestion.embedding import DeterministicTestEmbeddingGateway
from app.ab_expert.retrieval.reranker import DeterministicTestReranker
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.ab_expert.schemas.dchat import DchatWebhookRequest
from app.ab_expert.services.dchat_service import FakeDChatClient
from app.ab_expert.services.duty_service import DutyService
from app.ab_expert.services.history_service import HistoryService
from app.ab_expert.services.inbound_processing import InboundProcessingService
from app.ab_expert.services.inbound_service import InboundAcceptanceService
from app.db.session import AsyncSessionLocal


class RecordingPublisher:
    """本地演示不启动 Celery，仅记录投递的 run_id。"""

    def __init__(self):
        self.run_ids: list[str] = []

    def publish(self, run_id: str) -> str:
        self.run_ids.append(run_id)
        return f"demo-task-{run_id}"


async def main() -> None:
    """执行 Webhook ACK 和后续 Graph 处理。"""
    message_key = f"c5-demo-{uuid4().hex}"
    payload = DchatWebhookRequest(
        message_key=message_key,
        message_unique_id=f"stream-{uuid4().hex}",
        text="美东任务为什么等待资源调度？",
        user_id="c5-demo-user",
        username="c5.demo",
        channel_id="c5-demo-channel",
        bot_id="c5-demo-bot",
        groups=["ab_platform"],
    )

    async with AsyncSessionLocal() as session:
        publisher = RecordingPublisher()
        accepted = await InboundAcceptanceService(
            session,
            publisher,
        ).accept(payload=payload, trace_id="c5-demo-trace")

        retrieval = KnowledgeRetrievalService(
            session,
            embedding_gateway=DeterministicTestEmbeddingGateway(
                profile="test_dense_v1"
            ),
            reranker=DeterministicTestReranker(),
        )
        graph = build_expert_graph(
            GraphDependencies(
                duty_service=DutyService(session),
                history_service=HistoryService(session),
                knowledge_agent=DeterministicKnowledgeAgent(retrieval),
                answer_generator=DeterministicAnswerGenerator(),
                citation_validator=CitationValidator(),
            )
        )
        dchat = FakeDChatClient()
        processor = InboundProcessingService(
            session,
            graph=graph,
            dchat_client=dchat,
        )
        try:
            result = await processor.process_run(accepted.run_id)
        finally:
            await retrieval.close()

    print(
        json.dumps(
            {
                "ack": accepted.model_dump(mode="json"),
                "worker_result": result,
                "task_published_run_ids": publisher.run_ids,
                "dchat_messages": dchat.messages,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
