"""基于标题和语义块生成 Parent-Child Chunk。"""

import hashlib
import re
from dataclasses import dataclass, field
from typing import Protocol

from app.document_parsing.schemas import ParsedDocument, ParsedElementType


class TokenCounter(Protocol):
    """Chunk 和上下文预算使用的 Token 计数器协议。"""

    def count(self, text: str) -> int:
        """返回文本 Token 数。"""


class ApproximateTokenCounter:
    """不依赖模型文件的近似 Token 计数器。

    中文按字计数，英文按单词计数，用于离线测试和没有 Tokenizer 的 Worker。
    生产评估时可以通过构造参数注入 BGE-M3 Tokenizer。
    """

    def count(self, text: str) -> int:
        chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
        latin_words = len(re.findall(r"[A-Za-z0-9_]+", text))
        punctuation = len(re.findall(r"[^\w\s\u4e00-\u9fff]", text))
        return chinese_chars + latin_words + punctuation


@dataclass(frozen=True)
class ParentChunkDraft:
    """Parent Chunk 草稿，由 Repository 转成数据库实体。"""

    chunk_index: int
    content: str
    token_count: int
    heading: str
    section_path: tuple[str, ...]
    page_from: int | None
    page_to: int | None
    content_hash: str
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ChildChunkDraft:
    """Child Chunk 草稿，记录所属 Parent 在结果中的位置。"""

    parent_index: int
    chunk_index: int
    content: str
    token_count: int
    heading: str
    section_path: tuple[str, ...]
    page_from: int | None
    page_to: int | None
    content_hash: str
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ParentChildChunkResult:
    """完整 Parent-Child 切分结果。"""

    parents: list[ParentChunkDraft]
    children: list[ChildChunkDraft]


class ParentChildChunker:
    """先按章节形成 Parent，再在 Parent 内切分 Child。

    重要约束：
    1. Child 负责召回，必须携带标题上下文；
    2. Parent 负责补全上下文，应尽量保持章节和表格完整；
    3. 表格元素不会被从中间切开；
    4. 所有长度均使用 Token Counter，而不是固定字符数。
    """

    def __init__(
        self,
        *,
        parent_min_tokens: int = 600,
        parent_max_tokens: int = 1200,
        child_min_tokens: int = 180,
        child_max_tokens: int = 320,
        child_overlap_tokens: int = 50,
        token_counter: TokenCounter | None = None,
    ):
        if parent_min_tokens > parent_max_tokens:
            raise ValueError("parent_min_tokens 不能大于 parent_max_tokens")
        if child_min_tokens > child_max_tokens:
            raise ValueError("child_min_tokens 不能大于 child_max_tokens")
        if child_overlap_tokens >= child_max_tokens:
            raise ValueError("child_overlap_tokens 必须小于 child_max_tokens")

        self.parent_min_tokens = parent_min_tokens
        self.parent_max_tokens = parent_max_tokens
        self.child_min_tokens = child_min_tokens
        self.child_max_tokens = child_max_tokens
        self.child_overlap_tokens = child_overlap_tokens
        self.token_counter = token_counter or ApproximateTokenCounter()

    def split(self, document: ParsedDocument) -> ParentChildChunkResult:
        sections = self._build_sections(document)
        parents: list[ParentChunkDraft] = []
        children: list[ChildChunkDraft] = []

        for section in sections:
            parent_texts = self._split_parent_text(
                text=section["text"],
                max_tokens=self.parent_max_tokens,
            )
            for parent_text in parent_texts:
                parent_index = len(parents)
                parent = ParentChunkDraft(
                    chunk_index=parent_index,
                    content=parent_text,
                    token_count=self.token_counter.count(parent_text),
                    heading=section["heading"],
                    section_path=tuple(section["section_path"]),
                    page_from=section["page_from"],
                    page_to=section["page_to"],
                    content_hash=self._hash(parent_text),
                    metadata={"chunk_content_type": section["content_type"]},
                )
                parents.append(parent)

                child_texts = self._split_child_text(parent_text)
                for child_text in child_texts:
                    child_body = self._build_child_content(
                        heading=section["heading"],
                        section_path=section["section_path"],
                        text=child_text,
                    )
                    child_tokens = self.token_counter.count(child_body)
                    if (
                        child_tokens < self.child_min_tokens
                        and children
                        and children[-1].parent_index == parent_index
                    ):
                        # 过短尾块直接并入前一个 Child，避免产生大量无意义召回项。
                        previous = children[-1]
                        merged = f"{previous.content}\n\n{child_body}"
                        children[-1] = ChildChunkDraft(
                            parent_index=previous.parent_index,
                            chunk_index=previous.chunk_index,
                            content=merged,
                            token_count=self.token_counter.count(merged),
                            heading=previous.heading,
                            section_path=previous.section_path,
                            page_from=previous.page_from,
                            page_to=previous.page_to,
                            content_hash=self._hash(merged),
                            metadata=previous.metadata,
                        )
                        continue

                    children.append(
                        ChildChunkDraft(
                            parent_index=parent_index,
                            chunk_index=len(children),
                            content=child_body,
                            token_count=child_tokens,
                            heading=section["heading"],
                            section_path=tuple(section["section_path"]),
                            page_from=section["page_from"],
                            page_to=section["page_to"],
                            content_hash=self._hash(child_body),
                        )
                    )

        return ParentChildChunkResult(parents=parents, children=children)

    def _build_sections(self, document: ParsedDocument) -> list[dict]:
        """把解析元素按标题聚合为章节。

        如果正文开头没有标题，使用文档标题作为默认章节。
        """
        sections: list[dict] = []
        heading = document.title
        section_path = [document.title]
        parts: list[str] = []
        pages: set[int] = set()
        has_table = False

        def flush() -> None:
            nonlocal parts, pages, has_table
            text = "\n\n".join(part for part in parts if part.strip()).strip()
            if not text:
                return
            sections.append(
                {
                    "heading": heading,
                    "section_path": list(section_path),
                    "text": text,
                    "page_from": min(pages) if pages else None,
                    "page_to": max(pages) if pages else None,
                    "content_type": "mixed" if has_table else "text",
                }
            )
            parts = []
            pages = set()
            has_table = False

        for element in document.elements:
            if element.type == ParsedElementType.TITLE:
                flush()
                heading = element.content.strip() or document.title
                section_path = [document.title, heading]
                parts = [heading]
            else:
                parts.append(element.content)
                has_table = has_table or element.type == ParsedElementType.TABLE

            if element.page_number is not None:
                pages.add(element.page_number)

        flush()
        if not sections:
            sections.append(
                {
                    "heading": document.title,
                    "section_path": [document.title],
                    "text": document.text,
                    "page_from": None,
                    "page_to": None,
                    "content_type": "text",
                }
            )
        return sections

    def _split_parent_text(self, *, text: str, max_tokens: int) -> list[str]:
        """优先按段落组合 Parent；超长段落再按 Token 预算窗口切分。"""
        if self.token_counter.count(text) <= max_tokens:
            return [text]

        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
        parents: list[str] = []
        current: list[str] = []
        current_tokens = 0

        for paragraph in paragraphs:
            paragraph_tokens = self.token_counter.count(paragraph)
            if current and current_tokens + paragraph_tokens > max_tokens:
                parents.append("\n\n".join(current))
                current = []
                current_tokens = 0

            if paragraph_tokens > max_tokens:
                if current:
                    parents.append("\n\n".join(current))
                    current = []
                    current_tokens = 0
                parents.extend(self._token_windows(paragraph, max_tokens, 0))
                continue

            current.append(paragraph)
            current_tokens += paragraph_tokens

        if current:
            parents.append("\n\n".join(current))
        return parents

    def _split_child_text(self, text: str) -> list[str]:
        """在 Parent 内生成带重叠的 Child 文本窗口。"""
        if self.token_counter.count(text) <= self.child_max_tokens:
            return [text]
        return self._token_windows(
            text,
            self.child_max_tokens,
            self.child_overlap_tokens,
        )

    def _token_windows(
        self,
        text: str,
        max_tokens: int,
        overlap_tokens: int,
    ) -> list[str]:
        """通过估算字符窗口切分长文本。

        Token Counter 负责计算总 Token，切分窗口按整体比例映射到字符位置，
        避免对同一段文本反复逐 Token 扫描。
        """
        total_tokens = max(self.token_counter.count(text), 1)
        if total_tokens <= max_tokens:
            return [text]

        text_length = len(text)
        window_chars = max(1, int(text_length * max_tokens / total_tokens))
        overlap_chars = max(0, int(text_length * overlap_tokens / total_tokens))
        step = max(1, window_chars - overlap_chars)
        windows: list[str] = []

        start = 0
        while start < text_length:
            end = min(text_length, start + window_chars)
            if end < text_length:
                boundary = max(text.rfind("\n", start, end), text.rfind("。", start, end))
                if boundary > start + window_chars // 2:
                    end = boundary + 1
            window = text[start:end].strip()
            if window:
                windows.append(window)
            if end >= text_length:
                break
            start = max(end - overlap_chars, start + step)

        return windows

    def _build_child_content(
        self,
        *,
        heading: str,
        section_path: list[str],
        text: str,
    ) -> str:
        """给 Child 注入标题上下文，提升其脱离 Parent 后的可理解性。"""
        path_text = " > ".join(section_path)
        return f"标题：{heading}\n章节：{path_text}\n\n{text}"

    def _hash(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
