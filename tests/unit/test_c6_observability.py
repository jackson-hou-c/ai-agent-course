"""离线验证 C6 Langfuse 开关、内容保护和阶段观测降级。

测试不访问 Langfuse 服务，确保即使观测依赖不可用，业务链路仍能使用
NoopTraceRecorder 正常执行。
"""

from types import SimpleNamespace

from app.ab_expert.observability import (
    LangfuseTracer,
    NoopTraceRecorder,
    langfuse_tracer,
)
from app.ab_expert.observability.langfuse_tracer import (
    _INTERNAL_SPAN_MARKER,
    _mask_sensitive_otel_spans,
)
from app.core.config import settings


class FakeObservation:
    """记录 Langfuse Observation 更新的测试对象。"""

    def __init__(self):
        self.updates: list[dict] = []

    def update(self, **kwargs) -> None:
        """保存更新参数。"""
        self.updates.append(kwargs)


class FakeObservationManager:
    """模拟 Langfuse 同步 Context Manager。"""

    def __init__(self, observation: FakeObservation, captured: dict):
        self.observation = observation
        self.captured = captured

    def __enter__(self):
        return self.observation

    def __exit__(self, exc_type, exc, traceback):
        self.captured["closed"] = True
        return False


class FakeLangfuseClient:
    """记录根 Trace 和 Stage 启动参数的 Client。"""

    def __init__(self):
        self.starts: list[dict] = []
        self.flushed = False

    def create_trace_id(self, *, seed: str) -> str:
        """生成稳定测试 Trace ID。"""
        return f"lf-{seed}"

    def start_as_current_observation(self, **kwargs):
        """返回可关闭的 Observation Manager。"""
        captured = {"args": kwargs, "closed": False}
        self.starts.append(captured)
        return FakeObservationManager(FakeObservation(), captured)

    def flush(self) -> None:
        """记录刷新。"""
        self.flushed = True


class FakePropagationManager:
    """记录 propagate_attributes 调用并模拟上下文管理器。"""

    def __init__(self, captured: dict):
        self.captured = captured

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


def test_noop_trace_recorder_never_keeps_content() -> None:
    """关闭观测时不保留问题正文，阶段更新也不产生副作用。"""
    tracer = NoopTraceRecorder()

    with tracer.start_trace(
        business_trace_id="trace-1",
        run_id="run-1",
        question="敏感问题正文",
    ) as handle:
        with tracer.stage(
            name="retrieval",
            input_value=tracer.content("敏感问题正文"),
        ) as observation:
            observation.update(output={"count": 1})

    assert tracer.content("敏感问题正文") is None
    assert handle.langfuse_trace_id is None
    assert handle.callbacks == []


def test_disabled_langfuse_tracer_falls_back_to_noop() -> None:
    """Langfuse 未启用时不初始化外部 Client。"""
    tracer = LangfuseTracer(enabled=False, capture_content=False)

    with tracer.start_trace(
        business_trace_id="trace-disabled",
        run_id="run-disabled",
        question="正文",
    ) as handle:
        assert handle.langfuse_trace_id is None
        assert handle.callbacks == []

    tracer.flush()


def test_langfuse_trace_uses_deterministic_id_without_content(
    monkeypatch,
) -> None:
    """开启观测但关闭正文捕获时，只发送长度和脱敏元数据。"""
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-test")
    monkeypatch.setattr(
        langfuse_tracer,
        "CallbackHandler",
        lambda **kwargs: {"callback": "test"},
    )
    propagated: dict = {}

    def fake_propagate(**kwargs):
        propagated.update(kwargs)
        return FakePropagationManager(propagated)

    monkeypatch.setattr(
        langfuse_tracer,
        "propagate_attributes",
        fake_propagate,
    )
    client = FakeLangfuseClient()
    tracer = LangfuseTracer(
        client=client,
        enabled=True,
        capture_content=False,
    )

    with tracer.start_trace(
        business_trace_id="business-1",
        run_id="run-1",
        question="敏感问题正文",
        user_id="user-hash",
        session_id="session-hash",
        tags=["dchat", "ab-expert"],
    ) as handle:
        with tracer.stage(
            name="bm25",
            input_value=tracer.content("敏感问题正文"),
        ) as observation:
            observation.update(output={"count": 2})

    assert handle.langfuse_trace_id == "lf-business-1"
    assert handle.callbacks == [{"callback": "test"}]
    assert client.starts[0]["args"]["input"] == {"question_length": 6}
    assert client.starts[1]["args"]["input"] is None
    assert propagated["user_id"] == "user-hash"
    assert propagated["session_id"] == "session-hash"
    assert propagated["tags"] == ["dchat", "ab-expert"]


def test_masking_removes_callback_content_but_keeps_cost_attributes() -> None:
    """导出场只删除第三方 Span 的 input/output，保留模型与 Token 字段。"""
    callback_identifier = object()
    internal_identifier = object()
    params = SimpleNamespace(
        spans={
            callback_identifier: SimpleNamespace(
                name="ChatOpenAI",
                attributes={
                    "langfuse.observation.input": "敏感 Prompt",
                    "langfuse.observation.output": "敏感回答",
                    "langfuse.observation.model.name": "deepseek-chat",
                    "langfuse.observation.usage_details": '{"input": 10}',
                },
            ),
            internal_identifier: SimpleNamespace(
                name="elasticsearch-bm25",
                attributes={
                    "langfuse.observation.input": "safe-none",
                    "langfuse.observation.output": '{"candidate_count": 3}',
                    (
                        f"langfuse.observation.metadata."
                        f"{_INTERNAL_SPAN_MARKER}"
                    ): "true",
                },
            ),
        }
    )

    result = _mask_sensitive_otel_spans(params=params)

    assert result is not None
    patch = result.span_patches[callback_identifier]
    assert set(patch.delete_attributes) == {
        "langfuse.observation.input",
        "langfuse.observation.output",
    }
    assert internal_identifier not in result.span_patches
