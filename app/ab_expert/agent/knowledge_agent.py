"""单个 LangChain 知识 Agent：只负责调用 `search_ab_knowledge` Tool。"""

import json
from typing import Protocol

from langchain.agents import create_agent
from langchain_core.messages import BaseMessage
from langchain_core.tools import tool

from app.ab_expert.observability import NoopTraceRecorder, TraceRecorder
from app.ab_expert.retrieval.schemas import RequestContext, RetrievalResponse
from app.ab_expert.retrieval.service import KnowledgeRetrievalService
from app.langchain_models.model_factory import LangChainModelFactory


class KnowledgeAgentRunner(Protocol):
    """知识 Agent 节点依赖的最小协议。"""

    async def retrieve(
        self,
        *,
        question: str,
        context: RequestContext,
    ) -> RetrievalResponse:
        """调用知识检索 Tool 并返回证据。"""


class DeterministicKnowledgeAgent:
    """测试用知识 Agent，直接调用 RetrievalService。

    生产环境用 LangChain Agent 决定是否调用 Tool；自动化测试使用该实现，
    从而不需要外部 LLM，同时仍验证检索和后续 Answer/Citation 流程。
    """

    def __init__(
        self,
        retrieval_service: KnowledgeRetrievalService,
        *,
        tracer: TraceRecorder | None = None,
    ):
        self.retrieval_service = retrieval_service
        self.tracer = tracer or NoopTraceRecorder()

    async def retrieve(
        self,
        *,
        question: str,
        context: RequestContext,
    ) -> RetrievalResponse:
        with self.tracer.stage(
            name="search_ab_knowledge",
            as_type="tool",
            input_value=self.tracer.content(question),
        ) as observation:
            result = await self.retrieval_service.retrieve(
                question=question,
                context=context,
            )
            observation.update(
                output={
                    "evidence_count": len(result.evidence),
                    "fallback_reason": result.fallback_reason,
                }
            )
            return result


class LangChainKnowledgeAgent:
    """生产环境单个 LangChain Agent。

    Agent 只拥有一个工具 `search_ab_knowledge`。tenant、user 和 ACL 通过
    闭包中的 RequestContext 注入，模型无法修改。
    """

    def __init__(
        self,
        retrieval_service: KnowledgeRetrievalService,
        *,
        provider: str | None = None,
        model_name: str | None = None,
        tracer: TraceRecorder | None = None,
    ):
        self.retrieval_service = retrieval_service
        self.model = LangChainModelFactory.create(
            provider=provider,
            model=model_name,
            temperature=0,
        )
        self.tracer = tracer or NoopTraceRecorder()

    async def retrieve(
        self,
        *,
        question: str,
        context: RequestContext,
    ) -> RetrievalResponse:
        """强制 Agent 调用唯一检索 Tool，并解析 ToolMessage。"""

        @tool
        async def search_ab_knowledge(query: str) -> str:
            """检索当前用户有权访问的 AB 实验知识。"""
            result = await self.retrieval_service.retrieve(
                question=query,
                context=context,
            )
            return result.model_dump_json()

        agent = create_agent(
            model=self.model,
            tools=[search_ab_knowledge],
            system_prompt=(
                "你是 AB 实验知识检索 Agent。\n"
                "你必须调用 search_ab_knowledge，不能凭记忆回答。\n"
                "Tool 返回证据后停止，不要自行生成最终答案。\n"
                "不要修改 tenant、user、权限或文档版本。"
            ),
        )
        with self.tracer.stage(
            name="knowledge_agent",
            as_type="agent",
            input_value=self.tracer.content(question),
        ) as observation:
            result = await agent.ainvoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": question,
                        }
                    ]
                }
            )
            observation.update(
                output={
                    "message_count": len(result.get("messages", [])),
                }
            )
        retrieval_response = self._extract_tool_response(
            result.get("messages", [])
        )
        if retrieval_response is None:
            raise ValueError("知识 Agent 未调用 search_ab_knowledge")
        return retrieval_response

    def _extract_tool_response(
        self,
        messages: list[BaseMessage],
    ) -> RetrievalResponse | None:
        for message in reversed(messages):
            if getattr(message, "type", "") != "tool":
                continue
            if getattr(message, "name", "") != "search_ab_knowledge":
                continue
            content = message.content
            if isinstance(content, list):
                content = json.dumps(content, ensure_ascii=False)
            return RetrievalResponse.model_validate_json(str(content))
        return None
