"""Inbound Worker：执行 LangGraph、发送 DChat 并持久化业务结果。"""

import hashlib
import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.agent.answer import ANSWER_PROMPT_VERSION
from app.ab_expert.graph.state import ExpertGraphState, create_initial_state
from app.ab_expert.observability import NoopTraceRecorder, TraceRecorder
from app.ab_expert.repositories import (
    InboundTicketRepository,
    KnowledgeQueryLogRepository,
    OutboxRepository,
    WebhookEventRepository,
)
from app.ab_expert.schemas.recording import TurnRecordCommand
from app.ab_expert.services.dchat_service import DChatClient
from app.ab_expert.services.recorder_service import QaRecorderService
from app.core.config import settings
from app.core.exceptions import AppException, ErrorCode


class InboundProcessingService:
    """处理一个已 ACK 的 Webhook Run。

    副作用的执行顺序：
    1. Graph 得出最终业务结果；
    2. 先把最终答案、来源和 DChat 气泡 ID 保存到 PostgreSQL；
    3. 发送 DChat，成功后把工单切换为已投递终态；
    4. 写 Query Log；
    5. 通过 Outbox 写 qa_profile/qa_turn；
    6. 最后标记 Webhook Run 和入站 Outbox 完成。

    Graph State 和 LangGraph Checkpoint 只用于流程恢复，不是业务真值。
    用户可见回答、投递结果、Query Log 和历史轮次都以 PostgreSQL 为准。
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        graph,
        dchat_client: DChatClient,
        tracer: TraceRecorder | None = None,
    ):
        self.session = session
        self.graph = graph
        self.dchat_client = dchat_client
        self.tracer = tracer or NoopTraceRecorder()
        self.webhooks = WebhookEventRepository(session)
        self.tickets = InboundTicketRepository(session)
        self.outbox = OutboxRepository(session)
        self.query_logs = KnowledgeQueryLogRepository(session)

    async def process_run(self, run_id: str) -> dict[str, Any]:
        """执行一个 Run；相同 run_id 成功完成时直接返回。

        Celery 采用至少一次投递，可能在网络超时、进程退出或数据库提交后
        确认失败时再次执行同一任务。本方法因此分三段恢复：

        1. 已生成答案但未发送：复用已保存答案，不再次调用 Graph/LLM；
        2. 已拿到流式气泡 ID 但未 finish：复用该气泡继续发送；
        3. 已完成 DChat 投递但历史落库失败：不再次发送，只补写审计和历史。
        """
        event = await self.webhooks.get_by_run_id(run_id)
        if event is None:
            raise AppException(
                message="Webhook Run 不存在",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
            )
        if event.status == "done":
            return {
                "run_id": run_id,
                "status": "done",
                "duplicate": True,
            }

        ticket = await self.tickets.get_by_message_key(event.message_key)
        if ticket is None:
            raise AppException(
                message="工单不存在",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
            )

        await self.webhooks.mark_status(run_id=event.run_id, status="processing")
        await self.session.commit()

        try:
            business_trace_id = str(
                event.payload.get("trace_id") or event.message_key
            )
            with self.tracer.start_trace(
                business_trace_id=business_trace_id,
                run_id=run_id,
                question=ticket.question,
                metadata={
                    "message_key": event.message_key,
                    "ticket_id": str(ticket.id),
                    "channel_id": ticket.channel_id,
                    "bot_id": ticket.bot_id,
                },
                user_id=_hashed_trace_identifier(
                    "user",
                    ticket.dc_user_id,
                ),
                session_id=_hashed_trace_identifier(
                    "session",
                    f"{ticket.channel_id}:{ticket.dc_user_id}",
                ),
                tags=["dchat", "ab-expert"],
            ) as trace:
                try:
                    (
                        route,
                        answer,
                        answer_status,
                        retrieval,
                        stream_id,
                        already_sent,
                    ) = await self._prepare_reply(
                        event=event,
                        ticket=ticket,
                        callbacks=trace.callbacks,
                    )

                    if not already_sent:
                        async def persist_stream_started(
                            started_stream_id: str,
                        ) -> None:
                            """在 finish 前单独提交气泡 ID，缩小重复建流窗口。"""
                            async with self.session.begin():
                                await self.tickets.set_dchat_stream_id(
                                    ticket_id=ticket.id,
                                    dchat_stream_id=started_stream_id,
                                )

                        with self.tracer.stage(
                            name="dchat_send",
                            metadata={"send_mode": settings.dchat_send_mode},
                        ) as observation:
                            send_result = await self.dchat_client.send_reply(
                                channel_id=ticket.channel_id,
                                message_key=ticket.message_key,
                                text=answer,
                                message_unique_id=stream_id,
                                on_stream_started=persist_stream_started,
                            )
                            observation.update(
                                output={
                                    "success": send_result.success,
                                    "fallback_used": send_result.fallback_used,
                                    "stream_id_present": bool(
                                        send_result.message_unique_id
                                    ),
                                }
                            )
                        stream_id = send_result.message_unique_id
                        await self.session.commit()
                        async with self.session.begin():
                            await self.tickets.mark_reply_sent(
                                ticket_id=ticket.id,
                                answer_status=answer_status,
                                dchat_stream_id=stream_id,
                            )

                    # Graph 和 Retrieval 的读取会隐式开启事务。先结束只读事务，
                    # 后续 Query Log/Outbox 使用明确的短事务。
                    await self.session.commit()

                    if retrieval:
                        await self._write_query_log(
                            event=event,
                            ticket=ticket,
                            answer=answer,
                            answer_status=answer_status,
                            retrieval=retrieval,
                            langfuse_trace_id=trace.langfuse_trace_id,
                        )
                    await self._record_turn(
                        event=event,
                        ticket=ticket,
                        answer=answer,
                        answer_status=answer_status,
                        retrieval=retrieval,
                    )
                    async with self.session.begin():
                        await self.webhooks.mark_status(
                            run_id=event.run_id,
                            status="done",
                        )
                        await self.outbox.mark_done_by_key(
                            f"PROCESS_INBOUND:{event.run_id}"
                        )
                    result = {
                        "run_id": run_id,
                        "status": "done",
                        "route": route,
                        "answer_status": answer_status,
                        "message_unique_id": stream_id,
                    }
                    trace.update(
                        output={
                            "route": route,
                            "answer_status": answer_status,
                            "fallback_reason": retrieval.get(
                                "fallback_reason"
                            ),
                            "dchat_sent": stream_id is not None,
                        }
                    )
                    return result
                except Exception as exc:
                    trace.record_error(exc)
                    raise
        except Exception:
            await self.session.rollback()
            async with self.session.begin():
                await self.webhooks.mark_status(
                    run_id=event.run_id,
                    status="failed",
                )
            raise

    async def _prepare_reply(
        self,
        *,
        event,
        ticket,
        callbacks: list[Any] | None = None,
    ) -> tuple[str, str, str, dict[str, Any], str | None, bool]:
        """恢复已有回复计划，或运行 Graph 并持久化新的回复计划。

        返回值依次为 route、answer、answer_status、retrieval、stream_id 和
        already_sent。只有工单处于 replied/transferred/abstained 终态时才认为
        用户回复已经成功投递；仅仅生成答案或仅拿到 stream ID 都不算已发送。
        """
        already_sent = ticket.status in {
            "replied",
            "transferred",
            "abstained",
        }
        if ticket.answer_md:
            answer_status = (
                ticket.work_node
                if ticket.work_node
                in {"answered", "transferred", "abstained"}
                else "answered"
            )
            return (
                ticket.route or "KNOWLEDGE_QA",
                ticket.answer_md,
                answer_status,
                {"sources": ticket.sources_json},
                ticket.dchat_stream_id,
                already_sent,
            )

        payload = event.payload
        state = create_initial_state(
            run_id=str(event.run_id),
            trace_id=str(payload.get("trace_id") or ""),
            tenant_id=event.tenant_id,
            message_key=event.message_key,
            ticket_id=str(ticket.id),
            user_id=ticket.dc_user_id,
            username=ticket.username,
            user_role=str(payload.get("user_role") or "user"),
            groups=list(payload.get("groups") or []),
            orgs=list(payload.get("orgs") or []),
            channel_id=ticket.channel_id,
            bot_id=ticket.bot_id,
            question=ticket.question,
        )
        with self.tracer.stage(
            name="langgraph_workflow",
            metadata={"run_id": str(event.run_id)},
        ) as observation:
            started = time.perf_counter()
            result: ExpertGraphState = await self.graph.ainvoke(
                state,
                config={
                    "configurable": {"thread_id": event.run_id.hex},
                    "recursion_limit": 30,
                    "callbacks": callbacks or [],
                },
            )
            result["timings"] = {
                **result.get("timings", {}),
                "graph_total_ms": (time.perf_counter() - started) * 1000,
            }
            observation.update(
                output={
                    "route": result.get("route"),
                    "answer_status": result.get("answer_status"),
                    "fallback_reason": result.get("fallback_reason"),
                }
            )

        route = result.get("route") or "KNOWLEDGE_QA"
        answer_status = result.get("answer_status") or "failed"
        answer = result.get("final_answer") or "当前无法处理该问题，请稍后重试。"
        retrieval = result.get("retrieval") or {}
        if retrieval:
            retrieval["stage_timings"] = {
                **retrieval.get("stage_timings", {}),
                **result.get("timings", {}),
            }
        stream_id = event.message_unique_id

        # Graph 中的只读 SQL 会开启隐式事务。先结束该事务，再以独立短事务
        # 提交回复计划，保证 DChat 网络调用开始前答案已经可恢复。
        await self.session.commit()
        async with self.session.begin():
            await self.tickets.prepare_reply(
                ticket_id=ticket.id,
                route=route,
                answer_status=answer_status,
                answer_md=answer,
                sources=retrieval.get("sources", []),
                dchat_stream_id=stream_id,
            )
        return (
            route,
            answer,
            answer_status,
            retrieval,
            stream_id,
            False,
        )

    async def _write_query_log(
        self,
        *,
        event,
        ticket,
        answer: str,
        answer_status: str,
        retrieval: dict[str, Any],
        langfuse_trace_id: str | None,
    ) -> None:
        async with self.session.begin():
            existing = await self.query_logs.get_by_message_key(
                tenant_id=event.tenant_id,
                message_key=event.message_key,
            )
            if existing is not None:
                return

            selected_ids = [
                UUID(item["child_chunk_id"])
                for item in retrieval.get("evidence", [])
            ]
            timings = retrieval.get("stage_timings", {})
            latency_ms = int(sum(float(value) for value in timings.values()))
            await self.query_logs.create(
                trace_id=str(event.payload.get("trace_id") or event.message_key),
                tenant_id=event.tenant_id,
                user_id=ticket.dc_user_id,
                message_key=event.message_key,
                ticket_id=ticket.id,
                channel_id=ticket.channel_id,
                question=ticket.question,
                rewritten_question=retrieval.get("rewritten_query"),
                intent="KNOWLEDGE_QA",
                metadata_filter={},
                retrieval_mode=retrieval.get("retrieval_mode", "hybrid_rerank"),
                candidate_k=len(retrieval.get("candidate_snapshot", [])),
                final_k=len(retrieval.get("evidence", [])),
                candidate_snapshot=retrieval.get("candidate_snapshot", []),
                selected_chunk_ids=selected_ids,
                answer=answer,
                answer_status=answer_status,
                citations=retrieval.get("sources", []),
                fallback_reason=retrieval.get("fallback_reason"),
                model=settings.default_model,
                prompt_version=ANSWER_PROMPT_VERSION,
                stage_timings=timings,
                latency_ms=latency_ms,
                langfuse_trace_id=langfuse_trace_id,
            )

    async def _record_turn(
        self,
        *,
        event,
        ticket,
        answer: str,
        answer_status: str,
        retrieval: dict[str, Any],
    ) -> None:
        command = TurnRecordCommand(
            tenant_id=event.tenant_id,
            message_key=event.message_key,
            dc_user_id=ticket.dc_user_id,
            username=ticket.username,
            channel_id=ticket.channel_id,
            inbound_ticket_id=ticket.id,
            question=ticket.question,
            answer=answer,
            answer_type="B" if answer_status == "transferred" else "A",
            sources=retrieval.get("sources", []),
            trace_id=str(event.payload.get("trace_id") or event.message_key),
        )
        recorder = QaRecorderService(self.session)
        outbox_id = await recorder.enqueue_turn(command)
        await recorder.process_event(outbox_id)


def _hashed_trace_identifier(prefix: str, value: str) -> str:
    """生成稳定、不可逆的 Langfuse user/session 标识。"""
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]
    return f"{prefix}-{digest}"
