"""外部知识源连接器契约和本地 Fake 实现。"""

from app.ab_expert.ingestion.connectors.base import (
    ChangeAction,
    ChangePage,
    PermissionSnapshot,
    RawDocument,
    SourceChange,
    SourceConnector,
)
from app.ab_expert.ingestion.connectors.fake_cooper import FakeCooperConnector

__all__ = [
    "ChangeAction",
    "ChangePage",
    "FakeCooperConnector",
    "PermissionSnapshot",
    "RawDocument",
    "SourceChange",
    "SourceConnector",
]
