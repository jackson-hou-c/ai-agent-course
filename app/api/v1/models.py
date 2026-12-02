from fastapi import APIRouter

from app.core.config import settings
from app.schemas.response import ApiResponse


router = APIRouter()


@router.get("/models", response_model=ApiResponse[list[dict]])
async def list_models() -> ApiResponse[list[dict]]:
    models = []

    for model_name in settings.supported_models.split(","):
        model_name = model_name.strip()

        if not model_name:
            continue

        if model_name.startswith("deepseek"):
            provider = "deepseek"
        elif model_name.startswith("qwen"):
            provider = "qwen"
        elif model_name.startswith("gpt"):
            provider = "openai"
        else:
            provider = "unknown"

        models.append(
            {
                "model": model_name,
                "provider": provider,
                "support_stream": True,
                "support_tools": provider in ["deepseek", "qwen", "openai"],
            }
        )

    return ApiResponse[list[dict]](
        data=models
    )