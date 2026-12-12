"""文档解析结果的质量门禁。"""

from dataclasses import dataclass, field

from app.core.config import settings
from app.document_parsing.schemas import ParsedDocument, ParseStatus


@dataclass(frozen=True)
class QualityGateResult:
    """解析质量检查结果。

    errors 用于人可读排查，error_code 用于任务状态和重试判定。
    metrics 会写入 Ingestion Run，便于分析解析质量变化。
    """

    ok: bool
    error_code: str | None = None
    errors: list[str] = field(default_factory=list)
    metrics: dict[str, float | int] = field(default_factory=dict)


class DocumentQualityGate:
    """阻止空文档、乱码和解析失败内容进入 Embedding。"""

    def check(self, document: ParsedDocument) -> QualityGateResult:
        text = document.text.strip()
        text_length = len(text)
        element_count = len(document.elements)
        replacement_ratio = (
            text.count("\ufffd") / text_length if text_length else 1.0
        )
        errors: list[str] = []
        error_code: str | None = None

        if document.status in {
            ParseStatus.FAILED,
            ParseStatus.UNSUPPORTED,
            ParseStatus.NEED_OCR,
        }:
            errors.append(f"解析状态不可入库：{document.status.value}")
            error_code = f"PARSE_{document.status.value.upper()}"
        if text_length < settings.ingestion_min_content_chars:
            errors.append("解析后正文长度过短")
            error_code = error_code or "PARSE_EMPTY"
        if element_count == 0:
            errors.append("解析结果没有结构化元素")
            error_code = error_code or "PARSE_NO_ELEMENTS"
        if replacement_ratio > settings.ingestion_max_replacement_char_ratio:
            errors.append("正文替换字符比例过高，可能存在编码乱码")
            error_code = error_code or "PARSE_ENCODING_INVALID"

        metrics: dict[str, float | int] = {
            "content_chars": text_length,
            "element_count": element_count,
            "replacement_ratio": replacement_ratio,
        }
        return QualityGateResult(
            ok=not errors,
            error_code=error_code,
            errors=errors,
            metrics=metrics,
        )
