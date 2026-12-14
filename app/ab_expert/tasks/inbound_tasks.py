"""Celery Inbound Worker：运行 LangGraph 并处理 DChat 回复。"""

import asyncio

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.ab_expert.agent.answer import (
    CitationValidator,
    LangChainAnswerGenerator,
)
from app.ab_expert.agent.knowledge_agent import LangChainKnowledgeAgent
from app.ab_expert.graph.builder import GraphDependencies, build_expert_graph
from app.ab_expert.observability import LangfuseTracer
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.ab_expert.services.dchat_service import (
    DChatClient,
    FakeDChatClient,
    HttpDChatClient,
)
from app.ab_expert.services.duty_service import DutyService
from app.ab_expert.services.history_service import HistoryService
from app.ab_expert.services.inbound_processing import InboundProcessingService
from app.ab_expert.tasks.celery_app import celery_app
from app.core.config import settings
from app.db.session import AsyncSessionLocal, engine


def build_dchat_client() -> DChatClient:
    """按配置创建本地测试或真实 DChat Adapter。

    ``DCHAT_SEND_MODE=fake`` 只用于本地 HTTP 全链路联调：Worker 会实际执行
    Graph、检索、LLM、Query Log 和 qa_turn，但最终回复只进入 FakeDChatClient，
    不调用外部 DChat。生产配置校验禁止使用 fake 模式。
    """
    if settings.dchat_send_mode == "fake":
        return FakeDChatClient()
    return HttpDChatClient()


async def _process_inbound_run(run_id: str) -> dict:
    """构建真实依赖并执行一个 Inbound Run。

    Celery 的每个同步任务都通过 ``asyncio.run()`` 创建新事件循环。SQLAlchemy
    全局 Engine 的连接池不能跨事件循环复用，因此任务结束时必须 dispose，
    否则下一次重试可能报 ``Future attached to a different loop``。
    """
    tracer = LangfuseTracer()
    try:
        async with AsyncSessionLocal() as session:
            retrieval_service = KnowledgeRetrievalService(
                session,
                tracer=tracer,
            )
            try:
                async with AsyncPostgresSaver.from_conn_string(
                    settings.langgraph_checkpoint_url
                ) as checkpointer:
                    await checkpointer.setup()
                    graph = build_expert_graph(
                        GraphDependencies(
                            duty_service=DutyService(session),
                            history_service=HistoryService(session),
                            knowledge_agent=LangChainKnowledgeAgent(
                                retrieval_service,
                                tracer=tracer,
                            ),
                            answer_generator=LangChainAnswerGenerator(),
                            citation_validator=CitationValidator(),
                        ),
                        checkpointer=checkpointer,
                    )
                    service = InboundProcessingService(
                        session,
                        graph=graph,
                        dchat_client=build_dchat_client(),
                        tracer=tracer,
                    )
                    return await service.process_run(run_id)
            finally:
                await retrieval_service.close()
    finally:
        tracer.flush()
        # asyncio.run() 会在本任务结束后关闭事件循环。必须先关闭连接池，
        # 不能让 asyncpg 连接跨到 Celery 下一次重试创建的新事件循环。
        await engine.dispose()


@celery_app.task(
    bind=True,
    name="ab_expert.process_inbound_run",
    max_retries=3,
)
def process_inbound_run(self, *, run_id: str) -> dict:
    """Celery 入口：异步执行 DChat Inbound Run。"""
    try:
        return asyncio.run(_process_inbound_run(run_id))
    except Exception as exc:
        if self.request.retries < self.max_retries:
            raise self.retry(
                exc=exc,
                countdown=10 * (self.request.retries + 1),
            ) from exc
        raise
