"""AB实验小专家 FastAPI 路由。"""

from app.ab_expert.api.duty import router as duty_router
from app.ab_expert.api.history import router as history_router

__all__ = ["duty_router", "history_router"]
