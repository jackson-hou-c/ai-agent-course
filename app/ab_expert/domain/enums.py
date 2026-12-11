"""AB实验小专家模型和服务共享的稳定字符串枚举。"""

from enum import StrEnum


class WebhookEventStatus(StrEnum):
    RECEIVED = "received"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class TicketRoute(StrEnum):
    AUTO_ANSWER = "AUTO_ANSWER"
    TRANSFER = "TRANSFER"
    SET_DUTY = "SET_DUTY"
    HISTORY = "HISTORY"


class TicketWorkNode(StrEnum):
    RECEIVED = "received"
    RETRIEVED = "retrieved"
    REPLIED = "replied"
    TRANSFERRED = "transferred"
    CLOSED = "closed"


class QATurnAnswerType(StrEnum):
    AUTO_ANSWER = "A"
    TRANSFER = "B"


class DutySource(StrEnum):
    SELF = "self"
    OTHER = "other"
    ADMIN = "admin"


class FeedbackStatus(StrEnum):
    ASKED = "asked"
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    SUPERSEDED = "superseded"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class DocumentStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    DISABLED = "disabled"


class ProcessingStage(StrEnum):
    PENDING = "pending"
    PARSE = "parse"
    CHUNK = "chunk"
    EMBED = "embed"
    INDEX_VECTOR = "index_vector"
    INDEX_BM25 = "index_bm25"
    ACTIVATE = "activate"
    COMPLETED = "completed"


class DocumentPrincipalType(StrEnum):
    USER = "user"
    ROLE = "role"
    GROUP = "group"
    ORG = "org"


class ChunkLevel(StrEnum):
    PARENT = "parent"
    CHILD = "child"


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    ABSTAINED = "abstained"
    TRANSFERRED = "transferred"
    FAILED = "failed"


class IngestionRunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class EvaluationRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
