"""原始文档快照的对象存储抽象和本地实现。"""

from pathlib import Path, PurePosixPath
from typing import Protocol
from urllib.parse import quote

from app.core.config import settings


class StorageService(Protocol):
    """文档快照存储协议。

    生产环境实现 OSS/BOS Adapter 时保持这些方法，入库 Service 无需改变。
    """

    async def put_document(
        self,
        *,
        tenant_id: str,
        source_type: str,
        source_id: str,
        source_version: str,
        file_type: str,
        content: bytes,
    ) -> str:
        """保存原始文档并返回稳定 object_key。"""

    async def read_document(self, object_key: str) -> bytes:
        """按 object_key 读取原始文档。"""

    async def delete_document(self, object_key: str) -> None:
        """删除原始文档快照。"""


class LocalStorageService:
    """将文档快照写入本地目录，仅用于开发和测试。

    所有 object_key 都经过目录穿越检查，避免来源字段中的 "../"
    写到配置目录之外。
    """

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or settings.storage_root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    async def put_document(
        self,
        *,
        tenant_id: str,
        source_type: str,
        source_id: str,
        source_version: str,
        file_type: str,
        content: bytes,
    ) -> str:
        suffix = file_type if file_type.startswith(".") else f".{file_type}"
        object_key = "/".join(
            [
                quote(tenant_id, safe=""),
                quote(source_type, safe=""),
                quote(source_id, safe=""),
                f"{quote(source_version, safe='')}{suffix}",
            ]
        )
        target = self._resolve_key(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return object_key

    async def read_document(self, object_key: str) -> bytes:
        return self._resolve_key(object_key).read_bytes()

    async def delete_document(self, object_key: str) -> None:
        target = self._resolve_key(object_key)
        if target.exists():
            target.unlink()

    def materialize(self, object_key: str, target_path: Path) -> Path:
        """把本地快照复制到解析服务可使用的临时文件。"""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(self._resolve_key(object_key).read_bytes())
        return target_path

    def _resolve_key(self, object_key: str) -> Path:
        pure_key = PurePosixPath(object_key)
        if pure_key.is_absolute() or ".." in pure_key.parts:
            raise ValueError("非法 object_key")

        target = (self.root / Path(*pure_key.parts)).resolve()
        if self.root != target and self.root not in target.parents:
            raise ValueError("object_key 超出存储根目录")
        return target
