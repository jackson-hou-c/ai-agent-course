"""基于证据的 Answer Chain 和引用真实性校验。"""

from typing import Literal, Protocol

from pydantic import BaseModel, Field

from app.ab_expert.retrieval.schemas import EvidenceItem, RetrievalResponse
from app.langchain_models.model_factory import LangChainModelFactory

ANSWER_PROMPT_VERSION = "c6-answer-v2"


class CitationClaim(BaseModel):
    """回答中的一条声明与服务端证据编号的对应关系。"""

    citation_id: str
    claim: str


class AnswerDraft(BaseModel):
    """模型输出必须遵守的结构化回答格式。"""

    status: Literal["answered", "abstained"] = Field(
        description="能回答时用 answered，资料不足时用 abstained"
    )
    answer: str
    citations: list[CitationClaim] = Field(default_factory=list)


class ValidatedAnswer(BaseModel):
    """经过引用校验后可以发送的答案。"""

    status: str
    answer: str
    citations: list[CitationClaim]
    valid: bool
    invalid_citation_ids: list[str] = Field(default_factory=list)


class AnswerGenerator(Protocol):
    """Answer 节点协议。"""

    async def generate(
        self,
        *,
        question: str,
        retrieval: RetrievalResponse,
    ) -> AnswerDraft:
        """仅根据检索证据生成回答。"""


class DeterministicAnswerGenerator:
    """测试用证据摘要生成器。

    不调用 LLM，只复述检索证据并附带真实引用编号，用于验证 C5 图流程。
    """

    async def generate(
        self,
        *,
        question: str,
        retrieval: RetrievalResponse,
    ) -> AnswerDraft:
        if not retrieval.evidence:
            return AnswerDraft(status="abstained", answer="根据当前资料无法确认。")

        used = retrieval.evidence[:3]
        answer_parts = [
            f"{item.content}"
            for item in used
        ]
        citations = [
            CitationClaim(
                citation_id=item.citation_id,
                claim=item.content[:80],
            )
            for item in used
        ]
        return AnswerDraft(
            status="answered",
            answer="根据检索资料：\n" + "\n".join(answer_parts),
            citations=citations,
        )


class LangChainAnswerGenerator:
    """生产环境 LangChain Answer Chain。"""

    def __init__(
        self,
        *,
        provider: str | None = None,
        model_name: str | None = None,
    ):
        model = LangChainModelFactory.create(
            provider=provider,
            model=model_name,
            temperature=0,
        )
        self.chain = model.with_structured_output(AnswerDraft)

    async def generate(
        self,
        *,
        question: str,
        retrieval: RetrievalResponse,
    ) -> AnswerDraft:
        if not retrieval.evidence:
            return AnswerDraft(
                status="abstained",
                answer="根据当前资料无法确认。",
            )

        return await self.chain.ainvoke(
            [
                (
                    "system",
                    "你是 AB 实验答疑助手。只能使用给定资料回答；"
                    "引用只能使用 Context 中真实存在的 citation_id；"
                    "对于“为什么、怎么排查、如何处理”一类问题，只要 Context "
                    "给出了常见原因、排查方向或处理步骤，必须直接总结这些内容，"
                    "不要以“资料未给出具体原因”开头，也不要仅因无法确认当前"
                    "实时状态而拒答；"
                    "只有用户明确询问当前实时值、当前状态或剩余量，且 Context "
                    "没有该数据时，才返回 abstained，不得猜测；"
                    "answered 只保留与问题直接相关的事实，不要把转人工建议写进 "
                    "answered 正文；资料不足不得使用外部知识补事实。",
                ),
                (
                    "human",
                    f"问题：{question}\n\n"
                    f"可用资料：\n{retrieval.context}",
                ),
            ]
        )


class CitationValidator:
    """校验模型返回的引用编号确实存在于本次检索证据。"""

    def validate(
        self,
        *,
        answer: AnswerDraft,
        evidence: list[EvidenceItem],
    ) -> ValidatedAnswer:
        valid_ids = {item.citation_id for item in evidence}
        invalid_ids = [
            citation.citation_id
            for citation in answer.citations
            if citation.citation_id not in valid_ids
        ]
        if answer.status == "answered" and not answer.citations:
            invalid_ids.append("MISSING_CITATIONS")

        # 删除模型可能生成的 `[资料 1]` 中不存在的编号，但不篡改答案内容。
        if invalid_ids:
            return ValidatedAnswer(
                status="abstained",
                answer="当前回答引用校验失败，无法提供确定结论。",
                citations=answer.citations,
                valid=False,
                invalid_citation_ids=list(dict.fromkeys(invalid_ids)),
            )
        return ValidatedAnswer(
            status=answer.status,
            answer=answer.answer,
            citations=answer.citations,
            valid=True,
        )
