"""把最终 Child 证据和 Parent 上下文组装为 LLM Context。"""

from dataclasses import dataclass

from app.ab_expert.ingestion.parent_child_chunker import (
    ApproximateTokenCounter,
    TokenCounter,
)
from app.ab_expert.retrieval.schemas import (
    Candidate,
    EvidenceItem,
    EvidenceSource,
)
from app.models.ab_expert.knowledge import KnowledgeChunk, KnowledgeDocument


@dataclass(frozen=True)
class SelectedEvidence:
    """已通过访问权限复核的最终证据。"""

    child: KnowledgeChunk
    parent: KnowledgeChunk | None
    document: KnowledgeDocument
    candidate: Candidate


@dataclass(frozen=True)
class BuiltContext:
    """Context、来源和结构化证据。"""

    context: str
    evidence: list[EvidenceItem]
    sources: list[EvidenceSource]


class ContextBuilder:
    """在 Token Budget 内构建带来源编号的上下文。

    Child 提供精确召回位置，Parent 提供完整章节。相同 Parent 只保留一次，
    避免最终 Top 5 被同一章节的重复 Child 占满。
    """

    def __init__(self, *, token_counter: TokenCounter | None = None):
        self.token_counter = token_counter or ApproximateTokenCounter()

    def build(
        self,
        *,
        selected: list[SelectedEvidence],
        max_tokens: int,
    ) -> BuiltContext:
        context_parts: list[str] = []
        evidence_items: list[EvidenceItem] = []
        sources: list[EvidenceSource] = []
        seen_parents: set = set()
        used_tokens = 0

        for item in selected:
            parent_key = item.parent.id if item.parent else item.child.id
            if parent_key in seen_parents:
                continue
            seen_parents.add(parent_key)

            text = item.parent.content if item.parent else item.child.content
            citation_id = f"资料 {len(evidence_items) + 1}"
            part = self._format_part(citation_id=citation_id, item=item, text=text)
            part_tokens = self.token_counter.count(part)

            if evidence_items and used_tokens + part_tokens > max_tokens:
                continue
            if not evidence_items and part_tokens > max_tokens:
                text = self._truncate_to_budget(
                    text=text,
                    max_tokens=max_tokens,
                )
                part = self._format_part(
                    citation_id=citation_id,
                    item=item,
                    text=text,
                )
                part_tokens = self.token_counter.count(part)

            source = EvidenceSource(
                citation_id=citation_id,
                chunk_id=item.child.id,
                document_id=item.document.id,
                title=item.document.title,
                heading=item.child.heading,
                section_path=item.child.section_path,
                page_from=item.child.page_from,
                page_to=item.child.page_to,
                source_version=item.document.source_version,
                source_uri=item.document.source_uri,
                rerank_score=item.candidate.rerank_score,
            )
            context_parts.append(part)
            evidence_items.append(
                EvidenceItem(
                    citation_id=citation_id,
                    child_chunk_id=item.child.id,
                    parent_chunk_id=item.parent.id if item.parent else None,
                    content=text,
                    source=source,
                )
            )
            sources.append(source)
            used_tokens += part_tokens
            if used_tokens >= max_tokens:
                break

        return BuiltContext(
            context="\n\n".join(context_parts),
            evidence=evidence_items,
            sources=sources,
        )

    def _format_part(
        self,
        *,
        citation_id: str,
        item: SelectedEvidence,
        text: str,
    ) -> str:
        section = " > ".join(item.child.section_path) or item.child.heading or ""
        page = self._page_text(item.child)
        return (
            f"[{citation_id}]\n"
            f"标题：{item.document.title}\n"
            f"章节：{section}\n"
            f"版本：{item.document.source_version}\n"
            f"页码：{page}\n"
            f"内容：{text}"
        )

    def _truncate_to_budget(self, *, text: str, max_tokens: int) -> str:
        total_tokens = max(self.token_counter.count(text), 1)
        reserve = max(1, max_tokens - 40)
        char_limit = max(1, int(len(text) * reserve / total_tokens))
        return text[:char_limit].rstrip() + "…"

    def _page_text(self, chunk: KnowledgeChunk) -> str:
        if chunk.page_from is None:
            return "未标注"
        if chunk.page_to is None or chunk.page_to == chunk.page_from:
            return str(chunk.page_from)
        return f"{chunk.page_from}-{chunk.page_to}"
