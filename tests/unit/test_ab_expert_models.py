"""离线校验 AB实验小专家 ORM 注册和向量字段元数据。"""

from app.db.base import Base


def test_ab_expert_models_are_registered_in_metadata() -> None:
    assert {
        "duty_member",
        "feedback",
        "inbound_ticket",
        "knowledge_chunks",
        "knowledge_document_acls",
        "knowledge_documents",
        "knowledge_embeddings",
        "knowledge_query_logs",
        "outbox_event",
        "qa_profile",
        "qa_turn",
        "webhook_event",
    } <= set(Base.metadata.tables)


def test_embedding_column_has_locked_dimension() -> None:
    embedding_column = Base.metadata.tables["knowledge_embeddings"].c.embedding
    assert embedding_column.type.dim == 1024
