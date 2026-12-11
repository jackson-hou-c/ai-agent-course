import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_development_settings_have_safe_rag_defaults() -> None:
    settings = Settings(
        _env_file=None,
        app_env="development",
        rag_bm25_candidate_k=30,
        rag_vector_candidate_k=30,
        rag_final_k=5,
    )

    assert settings.embedding_provider == "bge_m3"
    assert settings.embedding_model == "BAAI/bge-m3"
    assert settings.embedding_dimension == 1024
    assert settings.reranker_model == "BAAI/bge-reranker-v2-m3"
    assert settings.langfuse_capture_content is False
    assert settings.ab_expert_tenant_id == "default"
    assert settings.database_url.endswith(
        "agent_user:agent_password@localhost:5432/agent_db"
    )


def test_production_settings_fail_without_required_secrets() -> None:
    with pytest.raises(ValidationError, match="Missing production settings"):
        Settings(
            _env_file=None,
            app_env="production",
            app_api_key="dev-api-key-123",
            embedding_model_revision="",
            dchat_base_url="",
            dchat_webhook_token="",
        )


def test_production_settings_accept_explicit_runtime_values() -> None:
    settings = Settings(
        _env_file=None,
        app_env="production",
        app_api_key="production-api-key",
        embedding_model_revision="release-2026-12",
        dchat_base_url="https://dchat.example.com",
        dchat_webhook_token="production-webhook-token",
    )

    assert settings.is_production is True


def test_final_k_cannot_exceed_candidate_count() -> None:
    with pytest.raises(ValidationError, match="RAG_FINAL_K"):
        Settings(
            _env_file=None,
            rag_bm25_candidate_k=3,
            rag_vector_candidate_k=30,
            rag_final_k=5,
        )
