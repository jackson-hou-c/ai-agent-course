from fastapi import APIRouter,Depends

from app.api.v1.chat import router as chat_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.health import router as health_router
from app.api.v1.rag import router as rag_router
from app.api.v1.models import router as models_router
from app.api.v1.agents import router as agents_router
from app.api.v1.prompts import router as prompts_router
from app.api.v1.structured_outputs import router as structured_outputs_router
from app.api.v1.tool_calling import router as tool_calling_router
from app.core.constants import ApiTag

from app.dependencies.auth import verify_api_key


api_router = APIRouter()


# 只想校验，不需要使用返回值
api_router.include_router(health_router, tags=[ApiTag.HEALTH])
api_router.include_router(chat_router, tags=[ApiTag.CHAT],dependencies=[Depends(verify_api_key)],)
api_router.include_router(conversations_router, tags=[ApiTag.CONVERSATIONS],dependencies=[Depends(verify_api_key)],)
api_router.include_router(rag_router, tags=[ApiTag.RAG],dependencies=[Depends(verify_api_key)],)
api_router.include_router(models_router, tags=[ApiTag.MODELS])
api_router.include_router(
    agents_router,
    tags=[ApiTag.AGENTS],
    dependencies=[Depends(verify_api_key)],
)
api_router.include_router(prompts_router, tags=["Prompts"])
api_router.include_router(
    structured_outputs_router,
    tags=["Structured Outputs"],
)
api_router.include_router(
    tool_calling_router,
    tags=["Tool Calling"],
)
