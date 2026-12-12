"""Cooper 等外部知识源连接器需要实现的最小契约。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class ChangeAction(StrEnum):
    """来源同步返回的文档变更类型。"""

    UPSERT = "upsert"
    DELETE = "delete"
    DISABLE = "disable"


@dataclass(frozen=True)
class PermissionSnapshot:
    """来源文档的权限快照。

    每个元素为 (主体类型, 主体 ID, 权限)，例如
    ("group", "ab_platform", "read")。
    """

    principals: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class SourceChange:
    """一次增量同步中的轻量变更描述。"""

    source_id: str
    source_version: str
    action: ChangeAction = ChangeAction.UPSERT
    source_updated_at: datetime | None = None


@dataclass(frozen=True)
class ChangePage:
    """一页增量变更结果及下一页游标。"""

    changes: list[SourceChange]
    next_cursor: str | None = None


@dataclass(frozen=True)
class RawDocument:
    """连接器拉取到的原始文档快照。"""

    source_id: str
    source_version: str
    title: str
    content: bytes
    file_type: str
    source_uri: str | None = None
    directory_id: str | None = None
    doc_type: str | None = None
    source_updated_at: datetime | None = None
    permissions: PermissionSnapshot = field(default_factory=PermissionSnapshot)


class SourceConnector(Protocol):
    """来源连接器协议。

    C3 先提供 FakeCooperConnector，用于稳定测试。
    真实 Cooper Connector 只需要实现相同方法，不改变入库服务。
    """

    async def list_changes(
        self,
        *,
        cursor: str | None = None,
        limit: int = 100,
    ) -> ChangePage:
        """列出一页增量变更。"""

    async def fetch_document(
        self,
        *,
        source_id: str,
        source_version: str,
    ) -> RawDocument:
        """拉取指定版本的原始文档。"""

    async def resolve_permissions(
        self,
        *,
        source_id: str,
        source_version: str,
    ) -> PermissionSnapshot:
        """解析文档 ACL 快照。"""
