"""集中注册 ORM 模型，供建库和 Alembic 迁移收集完整元数据。"""

from app.models.ab_expert import (
    DocumentACL,
    DutyMember,
    EvaluationCase,
    EvaluationDataset,
    EvaluationReport,
    EvaluationResult,
    EvaluationRun,
    Feedback,
    InboundTicket,
    IngestionRun,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
    KnowledgeFeedback,
    KnowledgeQueryLog,
    OutboxEvent,
    QAProfile,
    QATurn,
    WebhookEvent,
)
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User

__all__ = [
    "Conversation",
    "DocumentACL",
    "DutyMember",
    "EvaluationCase",
    "EvaluationDataset",
    "EvaluationReport",
    "EvaluationResult",
    "EvaluationRun",
    "Feedback",
    "InboundTicket",
    "IngestionRun",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "KnowledgeEmbedding",
    "KnowledgeFeedback",
    "KnowledgeQueryLog",
    "Message",
    "OutboxEvent",
    "QAProfile",
    "QATurn",
    "User",
    "WebhookEvent",
]

# 这里我们把模型统一导出。
# 后面创建表的时候，需要确保这些模型都被导入。
# 否则 SQLAlchemy 不知道有这些表。
# 这是很多新手容易踩的坑。
