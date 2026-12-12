"""RRF 多路召回融合。"""

from dataclasses import replace

from app.ab_expert.retrieval.schemas import Candidate


class RRFFuser:
    """使用 Reciprocal Rank Fusion 融合 BM25 和向量排名。

    BM25 分数与 Cosine 分数尺度不同，不能直接相加。RRF 只使用两个
    列表中的排名，因此不需要对异构分数做归一化。
    """

    def __init__(self, *, k: int = 60):
        if k <= 0:
            raise ValueError("RRF k 必须大于 0")
        self.k = k

    def fuse(self, *ranked_lists: list[Candidate]) -> list[Candidate]:
        merged: dict = {}

        for ranked_list in ranked_lists:
            for rank, candidate in enumerate(ranked_list, start=1):
                existing = merged.get(candidate.chunk_id)
                contribution = 1.0 / (self.k + rank)

                if existing is None:
                    merged[candidate.chunk_id] = replace(
                        candidate,
                        rrf_score=contribution,
                        matched_by=list(candidate.matched_by),
                    )
                    continue

                existing.rrf_score += contribution
                existing.keyword_score = max(
                    existing.keyword_score,
                    candidate.keyword_score,
                )
                existing.vector_score = max(
                    existing.vector_score,
                    candidate.vector_score,
                )
                if candidate.keyword_rank is not None:
                    existing.keyword_rank = candidate.keyword_rank
                if candidate.vector_rank is not None:
                    existing.vector_rank = candidate.vector_rank
                for source in candidate.matched_by:
                    if source not in existing.matched_by:
                        existing.matched_by.append(source)

        return sorted(
            merged.values(),
            key=lambda item: item.rrf_score,
            reverse=True,
        )
