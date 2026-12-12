"""统一文档解析入口：轻量格式使用现有 Parser，复杂格式可选 Docling。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.config import settings
from app.document_parsing.parsers import MarkdownDocumentParser
from app.document_parsing.schemas import ParsedDocument
from app.document_parsing.service import document_parsing_service


class AbDocumentParser:
    """按文件类型选择解析器，并统一返回 ParsedDocument。

    Markdown、HTML、TXT 使用项目现有 Parser，便于测试和保留标题结构。
    PDF/DOCX/PPTX 在 ingestion-worker 中可通过 Docling 解析。Docling 采用
    延迟导入，离线单元测试不要求安装大型文档解析依赖。
    """

    def __init__(self, *, docling_enabled: bool = False):
        self.docling_enabled = docling_enabled

    def parse(
        self,
        *,
        file_path: str | Path,
        tenant_id: str,
        created_by: str,
    ) -> ParsedDocument:
        path = Path(file_path)
        suffix = path.suffix.lower()

        should_use_docling = self.docling_enabled and suffix in {
            ".pdf",
            ".docx",
            ".pptx",
        }
        if should_use_docling:
            return self._parse_with_docling(
                path=path,
                tenant_id=tenant_id,
                created_by=created_by,
            )

        return document_parsing_service.parse_file(
            file_path=path,
            tenant_id=tenant_id,
            created_by=created_by,
        )

    def _parse_with_docling(
        self,
        *,
        path: Path,
        tenant_id: str,
        created_by: str,
    ) -> ParsedDocument:
        """将 Docling 导出结果交给 Markdown Parser 形成统一元素结构。"""
        try:
            from docling.document_converter import DocumentConverter
        except ImportError as exc:
            raise RuntimeError(
                "启用 Docling 解析前请安装 ingestion 可选依赖"
            ) from exc

        converter = DocumentConverter()
        result = converter.convert(str(path))
        markdown = result.document.export_to_markdown()

        with TemporaryDirectory(prefix="ab-docling-") as temp_dir:
            markdown_path = Path(temp_dir) / f"{path.stem}.md"
            markdown_path.write_text(markdown, encoding="utf-8")
            parsed = MarkdownDocumentParser().parse(
                file_path=markdown_path,
                tenant_id=tenant_id,
                created_by=created_by,
            )

        parsed.title = path.stem
        parsed.source_path = str(path)
        parsed.file_name = path.name
        parsed.file_type = path.suffix.lower()
        parsed.metadata.update(
            {
                "parser": "Docling",
                "original_file_name": path.name,
            }
        )
        return parsed


def build_ab_document_parser() -> AbDocumentParser:
    """根据配置创建 C3 默认解析器。"""
    return AbDocumentParser(
        docling_enabled=settings.app_env.lower() in {"prod", "production"}
    )
