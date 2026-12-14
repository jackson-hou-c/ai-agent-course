from fastapi import APIRouter

from app.ab_expert.api.duty import router as ab_expert_duty_router
from app.ab_expert.api.history import router as ab_expert_history_router
from app.ab_expert.api.retrieval import router as ab_expert_retrieval_router
from app.ab_expert.api.dchat import router as ab_expert_dchat_router
from app.api.v1.advanced_retrieval import router as advanced_retrieval_router
from app.api.v1.chat import router as chat_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.document_chunking import router as document_chunking_router
from app.api.v1.document_parsing import router as document_parsing_router
from app.api.v1.enterprise_kb import router as enterprise_kb_router
from app.api.v1.health import router as health_router
from app.api.v1.langchain_agent_rag import router as langchain_agent_rag_router
from app.api.v1.langchain_agents import router as langchain_agents_router
from app.api.v1.langchain_rag import router as langchain_rag_router
from app.api.v1.langchain_structured_outputs import (
    router as langchain_structured_outputs_router,
)
from app.api.v1.langchain_tools import router as langchain_tools_router
from app.api.v1.langgraph_ecommerce_agent import router as ecommerce_agent_router
from app.api.v1.langgraph_hitl import router as langgraph_hitl_router
from app.api.v1.langgraph_memory import router as langgraph_memory_router
from app.api.v1.langgraph_persistence import router as langgraph_persistence_router
from app.api.v1.models import router as models_router
from app.api.v1.prompts import router as prompts_router
from app.api.v1.rag_evaluation import router as rag_evaluation_router
from app.api.v1.structured_outputs import router as structured_outputs_router
from app.api.v1.tool_calling import router as tool_calling_router
from app.api.v1.vector_knowledge import router as vector_knowledge_router

api_router = APIRouter()

api_router.include_router(health_router, tags=["Health"])
api_router.include_router(conversations_router, tags=["Conversations"])
api_router.include_router(chat_router, tags=["Chat"])
api_router.include_router(models_router, tags=["Models"])
api_router.include_router(prompts_router, tags=["Prompts"])
api_router.include_router(structured_outputs_router, tags=["Structured Outputs"])
api_router.include_router(tool_calling_router, tags=["Tool Calling"])
api_router.include_router(
    langchain_structured_outputs_router,
    tags=["LangChain Structured Outputs"],
)
api_router.include_router(
    langchain_tools_router,
    tags=["LangChain Tools"],
)
api_router.include_router(
    langchain_agents_router,
    tags=["LangChain Agents"],
)
api_router.include_router(
    langchain_rag_router,
    tags=["LangChain RAG"],
)
api_router.include_router(
    langchain_agent_rag_router,
    tags=["LangChain Agent RAG"],
)
api_router.include_router(
    langgraph_persistence_router,
    tags=["LangGraph Persistence"],
)

api_router.include_router(
    langgraph_hitl_router,
    tags=["LangGraph HITL"],
)
api_router.include_router(
    langgraph_memory_router,
    tags=["LangGraph Memory"],
)
api_router.include_router(
    ecommerce_agent_router,
    tags=["Project 2 - LangGraph Ecommerce Agent"],
)

api_router.include_router(
    document_parsing_router,
    tags=["Document Parsing"],
)
api_router.include_router(
    document_chunking_router,
    tags=["Document Chunking"],
)
api_router.include_router(
    vector_knowledge_router,
    tags=["Vector Knowledge"],
)
api_router.include_router(
    advanced_retrieval_router,
    tags=["Advanced Retrieval"],
)
api_router.include_router(
    rag_evaluation_router,
    tags=["RAG Evaluation"],
)
api_router.include_router(
    enterprise_kb_router,
    tags=["Enterprise Knowledge Base"],
)
api_router.include_router(
    ab_expert_duty_router,
    tags=["AB Expert Duty"],
)
api_router.include_router(
    ab_expert_history_router,
    tags=["AB Expert History"],
)
api_router.include_router(
    ab_expert_retrieval_router,
    tags=["AB Expert Retrieval"],
)
api_router.include_router(
    ab_expert_dchat_router,
    tags=["AB Expert DChat"],
)
