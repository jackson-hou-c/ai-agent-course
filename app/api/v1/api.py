from fastapi import APIRouter

from app.api.v1.chat import router as chat_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.health import router as health_router
from app.api.v1.models import router as models_router
from app.api.v1.prompts import router as prompts_router
from app.api.v1.structured_outputs import router as structured_outputs_router
from app.api.v1.tool_calling import router as tool_calling_router


api_router = APIRouter()

api_router.include_router(health_router, tags=["Health"])
api_router.include_router(conversations_router, tags=["Conversations"])
api_router.include_router(chat_router, tags=["Chat"])
api_router.include_router(models_router, tags=["Models"])
api_router.include_router(prompts_router, tags=["Prompts"])
api_router.include_router(structured_outputs_router, tags=["Structured Outputs"])
api_router.include_router(tool_calling_router, tags=["Tool Calling"])