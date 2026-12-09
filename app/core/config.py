from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Enterprise AI Agent Platform"
    app_env: str = "development"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    app_debug: bool = True
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    app_api_key: str = "dev-api-key-123"

    log_level: str = "INFO"

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "agent_db"
    postgres_user: str = "agent_user"
    postgres_password: str = "agent_password"

    database_url: str = (
        "postgresql+asyncpg://agent_user:agent_password@postgres:5432/agent_db"
    )
    sync_database_url: str = (
        "postgresql+psycopg://agent_user:agent_password@postgres:5432/agent_db"
    )

    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    redis_url: str = "redis://redis:6379/0"
    redis_default_ttl_seconds: int = 300
    rate_limit_window_seconds: int = 60
    rate_limit_max_requests: int = 20

    storage_dir: str = "/app/storage"
    log_dir: str = "/app/logs"

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str = ""
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    dashscope_api_key: str = ""
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    default_llm_provider: str = "demo"
    default_llm_model: str = "demo-fast-model"
    supported_models: str = "deepseek-chat,qwen-plus,gpt-4o-mini"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def debug(self) -> bool:
        # 兼容旧代码使用的 settings.debug，实际值仍由 APP_DEBUG 控制。
        return self.app_debug

    @property
    def default_model(self) -> str:
        # 兼容旧代码使用的 settings.default_model。
        return self.default_llm_model

    @property
    def supported_model_list(self) -> list[str]:
        return [
            model.strip()
            for model in self.supported_models.split(",")
            if model.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
