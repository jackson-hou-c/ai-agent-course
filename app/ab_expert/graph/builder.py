"""构建 C5 LangGraph 业务工作流。"""

import time
from dataclasses import dataclass

from langgraph.graph import END, START, StateGraph

from app.ab_expert.agent.answer import (
    AnswerGenerator,
    CitationValidator,
)
from app.ab_expert.agent.knowledge_agent import KnowledgeAgentRunner
from app.ab_expert.graph.routing import ExpertRoute, route_question
from app.ab_expert.graph.state import ExpertGraphState
from app.ab_expert.retrieval.schemas import RequestContext, RetrievalResponse
from app.ab_expert.services.duty_service import DutyActor, DutyService
from app.ab_expert.services.history_service import HistoryService
from app.core.exceptions import AppException


@dataclass(frozen=True)
class GraphDependencies:
    """一次 Graph 运行所需的业务依赖。"""

    duty_service: DutyService
    history_service: HistoryService
    knowledge_agent: KnowledgeAgentRunner
    answer_generator: AnswerGenerator
    citation_validator: CitationValidator


def build_expert_graph(
    dependencies: GraphDependencies,
    *,
    checkpointer=None,
):
    """构建并编译 SET_DUTY/TRANSFER/HISTORY/KNOWLEDGE_QA 图。"""

    async def route_intent(state: ExpertGraphState) -> dict:
        started = time.perf_counter()
        route, reason, target = route_question(state["question"])
        timings = dict(state.get("timings", {}))
        timings["route_intent_ms"] = (time.perf_counter() - started) * 1000
        return {
            "route": route.value,
            "route_reason": reason,
            "duty_target": target,
            "timings": timings,
        }

    async def set_duty(state: ExpertGraphState) -> dict:
        actor = _actor_from_state(state)
        target = state.get("duty_target") or state["username"]
        try:
            result = await dependencies.duty_service.set_duty(
                actor=actor,
                target_ldap=target,
                scope="channel",
                channel_id=state["channel_id"],
            )
            duty = result.duty
            answer = (
                f"已将当前会话值班设置为 {duty.duty_ldap}。"
                if duty
                else "值班设置成功，但未返回有效值班记录。"
            )
            status = "answered"
            duty_ldap = duty.duty_ldap if duty else None
        except AppException as exc:
            answer = exc.message
            status = "abstained"
            duty_ldap = None
        return {
            "final_answer": answer,
            "answer_status": status,
            "duty_ldap": duty_ldap,
        }

    async def query_duty(state: ExpertGraphState) -> dict:
        result = await dependencies.duty_service.resolve_current(
            tenant_id=state["tenant_id"],
            channel_id=state["channel_id"],
        )
        if result.status == "ACTIVE" and result.duty:
            answer = f"当前值班人为 {result.duty.duty_ldap}，已转交人工处理。"
            duty_ldap = result.duty.duty_ldap
        else:
            answer = "当前尚未配置值班人，暂时无法转人工。"
            duty_ldap = None
        return {
            "route": ExpertRoute.TRANSFER.value,
            "final_answer": answer,
            "answer_status": "transferred",
            "duty_ldap": duty_ldap,
        }

    async def query_history(state: ExpertGraphState) -> dict:
        summary = await dependencies.history_service.summarize(
            tenant_id=state["tenant_id"],
            dc_user_id=state["user_id"],
            question=state["question"],
            limit=20,
        )
        return {
            "final_answer": summary.summary,
            "answer_status": "answered",
        }

    async def knowledge_agent(state: ExpertGraphState) -> dict:
        request_context = RequestContext(
            tenant_id=state["tenant_id"],
            user_id=state["user_id"],
            username=state["username"],
            roles=(state["user_role"],),
            groups=tuple(state.get("groups", [])),
            orgs=tuple(state.get("orgs", [])),
            trace_id=state["trace_id"],
        )
        started = time.perf_counter()
        try:
            retrieval = await dependencies.knowledge_agent.retrieve(
                question=state["question"],
                context=request_context,
            )
        except Exception:
            # Agent 或检索基础设施异常不能直接让已 ACK 的消息永久失败。
            # 用空的证据结果进入 grade_evidence，再由确定性分支转值班；
            # 异常细节留给日志和任务重试，不进入用户答案。
            retrieval = RetrievalResponse(
                original_query=state["question"],
                rewritten_query=state["question"],
                evidence=[],
                context="",
                sources=[],
                fallback_reason="knowledge_agent_failed",
                embedding_profile="unknown",
            )
        timings = dict(state.get("timings", {}))
        timings["knowledge_agent_ms"] = (time.perf_counter() - started) * 1000
        return {
            "retrieval": retrieval.model_dump(mode="json"),
            "fallback_reason": retrieval.fallback_reason,
            "timings": timings,
        }

    async def grade_evidence(state: ExpertGraphState) -> dict:
        retrieval = _retrieval_from_state(state)
        if retrieval.fallback_reason or not retrieval.evidence:
            return {
                "evidence_status": "INSUFFICIENT",
                "fallback_reason": (
                    retrieval.fallback_reason or "no_accessible_evidence"
                ),
            }
        return {"evidence_status": "SUFFICIENT"}

    async def generate_answer(state: ExpertGraphState) -> dict:
        retrieval = _retrieval_from_state(state)
        try:
            answer = await dependencies.answer_generator.generate(
                question=state["question"],
                retrieval=retrieval,
            )
        except Exception:
            # LLM 超时、结构化输出失败或供应商异常都统一交给 Citation
            # Validator 判定为无效回答，随后由条件边转值班。这里不伪造
            # 一个没有证据支撑的确定答案。
            return {
                "draft_answer": "",
                "citations": [],
            }
        return {
            "draft_answer": answer.answer,
            "draft_answer_status": answer.status,
            "citations": [
                citation.model_dump(mode="json")
                for citation in answer.citations
            ],
        }

    async def validate_citation(state: ExpertGraphState) -> dict:
        retrieval = _retrieval_from_state(state)
        from app.ab_expert.agent.answer import AnswerDraft, CitationClaim

        answer = AnswerDraft(
            status=state.get("draft_answer_status") or "answered",
            answer=state.get("draft_answer") or "",
            citations=[
                CitationClaim.model_validate(item)
                for item in state.get("citations", [])
            ],
        )
        validated = dependencies.citation_validator.validate(
            answer=answer,
            evidence=retrieval.evidence,
        )
        return {
            "final_answer": validated.answer,
            "answer_status": (
                validated.status if validated.valid else "abstained"
            ),
            "citations": [
                citation.model_dump(mode="json")
                for citation in validated.citations
            ],
            "citation_valid": validated.valid,
        }

    def route_after_intent(state: ExpertGraphState) -> str:
        return state["route"]

    def route_after_grade(state: ExpertGraphState) -> str:
        return (
            "generate_answer"
            if state.get("evidence_status") == "SUFFICIENT"
            else "query_duty"
        )

    def route_after_citation(state: ExpertGraphState) -> str:
        if (
            state.get("citation_valid")
            and state.get("answer_status") == "answered"
        ):
            return END
        return "query_duty"

    graph = StateGraph(ExpertGraphState)
    graph.add_node("route_intent", route_intent)
    graph.add_node("set_duty", set_duty)
    graph.add_node("query_duty", query_duty)
    graph.add_node("query_history", query_history)
    graph.add_node("knowledge_agent", knowledge_agent)
    graph.add_node("grade_evidence", grade_evidence)
    graph.add_node("generate_answer", generate_answer)
    graph.add_node("validate_citation", validate_citation)

    graph.add_edge(START, "route_intent")
    graph.add_conditional_edges(
        "route_intent",
        route_after_intent,
        {
            ExpertRoute.SET_DUTY.value: "set_duty",
            ExpertRoute.TRANSFER.value: "query_duty",
            ExpertRoute.HISTORY.value: "query_history",
            ExpertRoute.KNOWLEDGE_QA.value: "knowledge_agent",
        },
    )
    graph.add_edge("set_duty", END)
    graph.add_edge("query_duty", END)
    graph.add_edge("query_history", END)
    graph.add_edge("knowledge_agent", "grade_evidence")
    graph.add_conditional_edges(
        "grade_evidence",
        route_after_grade,
        {
            "generate_answer": "generate_answer",
            "query_duty": "query_duty",
        },
    )
    graph.add_edge("generate_answer", "validate_citation")
    graph.add_conditional_edges(
        "validate_citation",
        route_after_citation,
        {
            END: END,
            "query_duty": "query_duty",
        },
    )
    return graph.compile(checkpointer=checkpointer)


def _actor_from_state(state: ExpertGraphState) -> DutyActor:
    return DutyActor(
        tenant_id=state["tenant_id"],
        user_id=state["user_id"],
        username=state["username"],
        is_admin=state.get("user_role") == "admin",
    )


def _retrieval_from_state(state: ExpertGraphState) -> RetrievalResponse:
    value = state.get("retrieval")
    if not value:
        raise ValueError("Graph State 缺少检索结果")
    return RetrievalResponse.model_validate(value)
