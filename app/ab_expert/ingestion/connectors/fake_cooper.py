"""内存版 Cooper 连接器，用于本地开发和可重复集成测试。"""

from app.ab_expert.ingestion.connectors.base import (
    ChangeAction,
    ChangePage,
    PermissionSnapshot,
    RawDocument,
    SourceChange,
)
from app.core.exceptions import AppException, ErrorCode


class FakeCooperConnector:
    """从内存文档集合模拟 Cooper 增量同步。

    设计原则：
    1. 不访问真实内网；
    2. 返回结构与正式 Connector 一致；
    3. 重复同步相同版本时结果稳定；
    4. 不把文档内容写进日志。
    """

    def __init__(self, documents: list[RawDocument]):
        self._documents = {
            (document.source_id, document.source_version): document
            for document in documents
        }
        self._ordered_keys = list(self._documents)

    async def list_changes(
        self,
        *,
        cursor: str | None = None,
        limit: int = 100,
    ) -> ChangePage:
        """按稳定顺序分页返回 upsert 变更。"""
        offset = int(cursor or "0")
        keys = self._ordered_keys[offset : offset + limit]
        next_offset = offset + len(keys)
        next_cursor = str(next_offset) if next_offset < len(self._ordered_keys) else None

        changes = [
            SourceChange(
                source_id=source_id,
                source_version=source_version,
                action=ChangeAction.UPSERT,
                source_updated_at=self._documents[
                    (source_id, source_version)
                ].source_updated_at,
            )
            for source_id, source_version in keys
        ]
        return ChangePage(changes=changes, next_cursor=next_cursor)

    async def fetch_document(
        self,
        *,
        source_id: str,
        source_version: str,
    ) -> RawDocument:
        document = self._documents.get((source_id, source_version))
        if document is None:
            raise AppException(
                message="Fake Cooper 文档不存在",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
                data={
                    "source_id": source_id,
                    "source_version": source_version,
                },
            )
        return document

    async def resolve_permissions(
        self,
        *,
        source_id: str,
        source_version: str,
    ) -> PermissionSnapshot:
        document = await self.fetch_document(
            source_id=source_id,
            source_version=source_version,
        )
        return document.permissions
