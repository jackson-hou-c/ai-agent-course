from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = Field(default="AI Agent Course API")
    app_env: str = Field(default="development")
    app_version: str = Field(default="0.1.0")
    app_host: str = Field(default="0.0.0.0")
    app_port: int = Field(default=8000, ge=1, le=65535)
    api_v1_prefix: str = Field(default="/api/v1")
    debug: bool = Field(default=True)
    log_level: str = Field(default="INFO")

    app_api_key: str = Field(default="dev-api-key-123")
    ab_expert_tenant_id: str = Field(default="default", min_length=1)

    default_llm_provider: str = Field(default="deepseek")
    default_model: str = Field(default="deepseek-chat")
    supported_models: str = Field(default="deepseek-chat,qwen-plus,gpt-4o-mini")

    database_url: str = Field(
        default="postgresql+asyncpg://agent_user:agent_password@localhost:5432/agent_db"
    )
    redis_url: str = Field(default="redis://:redis123@localhost:6379/0")
    celery_broker_url: str = Field(default="redis://:redis123@localhost:6379/1")
    celery_result_backend: str = Field(default="redis://:redis123@localhost:6379/2")
    redis_default_ttl_seconds: int = Field(default=300)
    rate_limit_window_seconds: int = Field(default=60)
    rate_limit_max_requests: int = Field(default=20)
    storage_root: str = Field(default="storage/ab_expert")

    openai_api_key: str = Field(default="")
    openai_base_url: str = Field(default="https://api.openai.com/v1")

    deepseek_api_key: str = Field(default="")
    deepseek_base_url: str = Field(default="https://api.deepseek.com")

    dashscope_api_key: str = Field(default="")
    qwen_base_url: str = Field(default="https://dashscope.aliyuncs.com/compatible-mode/v1")

    elasticsearch_url: str = Field(default="http://localhost:9200")
    elasticsearch_username: str = Field(default="")
    elasticsearch_password: str = Field(default="")
    elasticsearch_index_alias: str = Field(default="ab_knowledge_chunks_current")
    elasticsearch_verify_certs: bool = Field(default=True)
    elasticsearch_request_timeout_seconds: float = Field(default=10.0, gt=0)

    embedding_provider: Literal["bge_m3", "qwen"] = Field(default="bge_m3")
    embedding_model: str = Field(default="BAAI/bge-m3")
    embedding_model_revision: str = Field(default="")
    embedding_runtime: Literal["flagembedding", "api"] = Field(default="flagembedding")
    embedding_profile: str = Field(default="bge_m3_dense_v1")
    embedding_dimension: int = Field(default=1024, ge=1)
    embedding_api_url: str = Field(default="http://localhost:8001")
    embedding_batch_size: int = Field(default=16, ge=1)
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)
    inference_device: str = Field(default="auto")
    inference_use_fp16: bool = Field(default=True)

    reranker_model: str = Field(default="BAAI/bge-reranker-v2-m3")
    reranker_model_revision: str = Field(default="")
    reranker_api_url: str = Field(default="http://localhost:8001")
    reranker_timeout_seconds: float = Field(default=3.0, gt=0)

    rag_bm25_candidate_k: int = Field(default=30, ge=1)
    rag_vector_candidate_k: int = Field(default=30, ge=1)
    rag_rrf_k: int = Field(default=60, ge=1)
    rag_final_k: int = Field(default=5, ge=1)
    rag_context_max_tokens: int = Field(default=6000, ge=1)
    rag_query_rewrite_timeout_ms: int = Field(default=1200, ge=1)
    rag_parent_min_tokens: int = Field(default=600, ge=1)
    rag_parent_max_tokens: int = Field(default=1200, ge=1)
    rag_child_min_tokens: int = Field(default=180, ge=1)
    rag_child_max_tokens: int = Field(default=320, ge=1)
    rag_child_overlap_tokens: int = Field(default=50, ge=0)
    rag_min_rerank_score: float = Field(default=0.1, ge=0.0, le=1.0)
    ingestion_min_content_chars: int = Field(default=50, ge=1)
    ingestion_max_replacement_char_ratio: float = Field(default=0.01, ge=0, le=1)

    langfuse_enabled: bool = Field(default=False)
    langfuse_public_key: str = Field(default="")
    langfuse_secret_key: str = Field(default="")
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("LANGFUSE_HOST", "LANGFUSE_BASE_URL"),
    )
    langfuse_capture_content: bool = Field(default=False)

    ragas_enabled: bool = Field(default=False)
    ragas_batch_size: int = Field(default=4, ge=1)
    ragas_min_faithfulness: float = Field(default=0.70, ge=0.0, le=1.0)
    ragas_min_answer_relevance: float = Field(default=0.70, ge=0.0, le=1.0)
    ragas_min_context_relevance: float = Field(default=0.60, ge=0.0, le=1.0)
    ragas_min_answer_correctness: float = Field(default=0.70, ge=0.0, le=1.0)

    dchat_base_url: str = Field(default="")
    dchat_bot_id: str = Field(default="")
    dchat_webhook_token: str = Field(default="")
    dchat_client_id: str = Field(default="")
    dchat_client_secret: str = Field(default="")
    dchat_send_mode: Literal["http", "fake"] = Field(default="http")
    dchat_ack_deadline_ms: int = Field(default=5000, ge=1)
    dchat_outbound_qps: int = Field(default=5, ge=1)
    langgraph_checkpoint_url: str = Field(
        default="postgresql://agent_user:agent_password@localhost:5432/agent_db"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def supported_model_list(self) -> list[str]:
        return [
            model.strip()
            for model in self.supported_models.split(",")
            if model.strip()
        ]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"prod", "production"}

    @model_validator(mode="after")
    def validate_runtime_settings(self) -> "Settings":
        if self.rag_final_k > self.rag_bm25_candidate_k:
            raise ValueError("RAG_FINAL_K cannot exceed RAG_BM25_CANDIDATE_K")

        if self.rag_final_k > self.rag_vector_candidate_k:
            raise ValueError("RAG_FINAL_K cannot exceed RAG_VECTOR_CANDIDATE_K")
        if self.rag_parent_min_tokens > self.rag_parent_max_tokens:
            raise ValueError("RAG_PARENT_MIN_TOKENS cannot exceed RAG_PARENT_MAX_TOKENS")
        if self.rag_child_min_tokens > self.rag_child_max_tokens:
            raise ValueError("RAG_CHILD_MIN_TOKENS cannot exceed RAG_CHILD_MAX_TOKENS")
        if self.rag_child_overlap_tokens >= self.rag_child_max_tokens:
            raise ValueError(
                "RAG_CHILD_OVERLAP_TOKENS must be less than RAG_CHILD_MAX_TOKENS"
            )

        if self.is_production:
            missing: list[str] = []

            if self.dchat_send_mode == "fake":
                raise ValueError("DCHAT_SEND_MODE=fake is forbidden in production")
            if self.app_api_key == "dev-api-key-123":
                missing.append("APP_API_KEY")
            if not self.embedding_model_revision:
                missing.append("EMBEDDING_MODEL_REVISION")
            if not self.dchat_base_url:
                missing.append("DCHAT_BASE_URL")
            if (
                not self.dchat_webhook_token
                or self.dchat_webhook_token == "dev-webhook-token"
            ):
                missing.append("DCHAT_WEBHOOK_TOKEN")
            if not self.dchat_client_id:
                missing.append("DCHAT_CLIENT_ID")
            if not self.dchat_client_secret:
                missing.append("DCHAT_CLIENT_SECRET")
            if self.langfuse_enabled and (
                not self.langfuse_public_key or not self.langfuse_secret_key
            ):
                missing.append("LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY")

            if missing:
                raise ValueError(
                    "Missing production settings: " + ", ".join(missing)
                )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
