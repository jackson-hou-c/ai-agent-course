from fastapi import FastAPI,Query
from app.schemas.chat import ChatRequest,ChatResponse
from app.service.chat_service import chat_with_ai

# from app.api.v1.chat import router as chat_router
# from app.api.v1.health import router as health_router
# from app.api.v1.conversations import router as conversation_router
# from app.api.v1.rag import router as rag_router

from app.api.v1.api import api_router

from app.core.config import settings
from app.core.exception_handlers import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import register_middleware

from contextlib import asynccontextmanager
from app.redis.client import close_redis

from fastapi.middleware.cors import CORSMiddleware

from app.core.observability import langfuse

# uvicorn app.main:app --reload
# 启动 Uvicorn，找到 app/main.py 文件里面的 app 对象，把它作为 Web 应用跑起来。

# app = FastAPI(
#     title=settings.app_name,
#     description="Python + FastAPI + LLM AI Agent 开发实战",
#     version=settings.app_version,
#     debug=settings.debug
# )

# # app.include_router(health_router, prefix=settings.api_v1_prefix, tags=["Health"])
# # app.include_router(chat_router, prefix=settings.api_v1_prefix, tags=["Chat"])
# # app.include_router(conversation_router,prefix=settings.api_v1_prefix,tags=["Conversations"])
# # app.include_router(rag_router, prefix=settings.api_v1_prefix, tags=["RAG"])

# app.include_router(api_router, prefix=settings.api_v1_prefix)


# @app.get("/")
# async def root():
#     return {
#         "message": settings.app_name,
#         "env": settings.app_env,
#         "version": settings.app_version,
#     }


# # @app.get("/health")
# # async def health():
# #     return {
# #         "status": "ok"
# #     }

# @app.get("/users/{user_id}")
# async def get_user(user_id:int):
#     return{
#         "user_id": user_id,
#         "name": f"用户 {user_id}"
#     }

# @app.get("/search")
# async def search(
#     q:str = Query(...,min_length=1, max_length=50, description="搜索关键词"),
#     page: int = Query(default=1, ge=1, description="页码"),
#     page_size: int =  Query(default=10, ge=1, le=100, description="每页数量")
# ):
#     return{
#         "q": q,
#         "page": page,
#         "page_size": page_size
#     }

# @app.post("/chat",response_model=ChatResponse)
# async def chat(request:ChatRequest):
#     return await chat_with_ai(request)

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_redis()
    
    yield
    langfuse.flush()


def create_app() -> FastAPI:
    setup_logging()

    app = FastAPI(
        title=settings.app_name,
        description="Python + FastAPI + LLM + Agent 开发实战",
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    register_middleware(app)
    register_exception_handlers(app)

    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/")
    async def root():
        return {
            "message": settings.app_name,
            "env": settings.app_env,
            "version": settings.app_version,
        }

    return app





app = create_app()


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "null",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
