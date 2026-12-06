from langgraph.types import Command

from app.core.exceptions import AppException, ErrorCode
from app.langgraph_hitl.graph_factory import build_memory_hitl_graph
from app.langgraph_hitl.schemas import create_initial_state


class LangGraphHITLService:
    def __init__(self):
        # 教学版用内存 checkpointer。
        # 生产环境替换成 AsyncPostgresSaver。
        self.graph = build_memory_hitl_graph()

    def build_thread_id(
        self,
        tenant_id: str,
        user_id: str,
        conversation_id: str,
    ) -> str:
        return f"{tenant_id}:{user_id}:{conversation_id}"

    def build_config(
        self,
        thread_id: str,
    ) -> dict:
        return {
            "configurable": {
                "thread_id": thread_id
            }
        }

    def start(
        self,
        user_question: str,
        tenant_id: str,
        user_id: str,
        conversation_id: str,
    ) -> dict:
        thread_id = self.build_thread_id(
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        config = self.build_config(thread_id)

        result = self.graph.invoke(
            create_initial_state(user_question),
            config=config,
        )

        return {
            "thread_id": thread_id,
            "result": result,
        }

    def resume(
        self,
        tenant_id: str,
        user_id: str,
        conversation_id: str,
        decision: dict,
    ) -> dict:
        thread_id = self.build_thread_id(
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        config = self.build_config(thread_id)
        snapshot = self.graph.get_state(config)

        if not snapshot.values:
            raise AppException(
                message=(
                    "没有找到待恢复的人工审核任务。"
                    "请确认 conversation_id、user_id 和 tenant_id 与发起时一致；"
                    "如果服务已重启，需要重新发起审核流程。"
                ),
                code=ErrorCode.NOT_FOUND,
                status_code=409,
            )

        if not snapshot.next:
            raise AppException(
                message="该任务当前没有等待人工审核，可能已经处理完成。",
                code=ErrorCode.BAD_REQUEST,
                status_code=409,
            )

        result = self.graph.invoke(
            Command(resume=decision),
            config=config,
        )

        return {
            "thread_id": thread_id,
            "result": result,
        }

    def get_state(
        self,
        tenant_id: str,
        user_id: str,
        conversation_id: str,
    ) -> dict:
        thread_id = self.build_thread_id(
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        config = self.build_config(thread_id)

        snapshot = self.graph.get_state(config)

        return {
            "thread_id": thread_id,
            "values": snapshot.values,
            "next": snapshot.next,
            "config": snapshot.config,
        }


langgraph_hitl_service = LangGraphHITLService()
