"""
LangSmith RAG Evaluation 示例。

说明：
1. 这个文件展示生产环境评估平台思路。
2. 默认不运行。
3. 需要配置 LANGSMITH_API_KEY。
"""


def demo_langsmith_evaluate():
    from langsmith import evaluate

    def rag_app(inputs: dict) -> dict:
        question = inputs["question"]

        # 这里可以调用你的真实 RAG 应用。
        return {
            "answer": f"这里返回问题 {question} 的 RAG 回答",
            "sources": [],
        }

    def answer_contains_expected(outputs: dict, reference_outputs: dict) -> bool:
        expected_keywords = reference_outputs.get("expected_keywords", [])
        answer = outputs.get("answer", "")

        return all(
            keyword in answer
            for keyword in expected_keywords
        )

    results = evaluate(
        rag_app,
        data="enterprise-rag-golden-dataset",
        evaluators=[answer_contains_expected],
        experiment_prefix="rag-eval-demo",
    )

    return results