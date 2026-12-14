"""Langfuse Trace、Graph Stage 和 LangChain Callback 的容错封装。

观测必须满足三个边界：

1. Langfuse 关闭、网络不可用或 SDK 初始化失败时，业务继续运行；
2. 默认不把问题、文档正文、Prompt、Token 或 ACL 发送到 Langfuse；
3. 业务 trace_id 与 Langfuse trace 通过确定性 seed 对齐，便于从 PostgreSQL
   Query Log 跳转到观测平台。

本模块只提供观测能力，不负责业务状态、权限或评估结论。
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import settings

logger = logging.getLogger(__name__)

try:
    from langfuse import Langfuse, propagate_attributes
    from langfuse.langchain import CallbackHandler
except ImportError:  # pragma: no cover - 依赖可选安装，测试通过开关覆盖
    Langfuse = None
    propagate_attributes = None
    CallbackHandler = None

_INTERNAL_SPAN_MARKER = "_ab_expert_internal_span"
_CONTENT_ATTRIBUTE_KEYS = (
    "langfuse.observation.input",
    "langfuse.observation.output",
)


class TraceObservation(Protocol):
    """一个 Langfuse Stage 可更新的最小接口。"""

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        level: str | None = None,
        status_message: str | None = None,
    ) -> None:
        """更新 Stage 输出、脱敏元数据或状态。"""


class TraceRecorder(Protocol):
    """业务代码依赖的观测协议。"""

    capture_content: bool

    def content(self, value: Any) -> Any:
        """按配置决定是否返回正文内容。"""

    @contextmanager
    def start_trace(
        self,
        *,
        business_trace_id: str,
        run_id: str,
        question: str,
        metadata: dict[str, Any] | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        tags: list[str] | None = None,
    ) -> Iterator[TraceHandle]:
        """开启一次根 Trace。"""

    @contextmanager
    def stage(
        self,
        *,
        name: str,
        as_type: str = "span",
        metadata: dict[str, Any] | None = None,
        input_value: Any = None,
    ) -> Iterator[TraceObservation]:
        """在当前 Trace 下开启一个子 Stage。"""

    def flush(self) -> None:
        """尽力刷新缓冲，不让观测异常影响任务结果。"""


class _NoopObservation:
    """关闭观测时使用的空 Stage。"""

    def update(self, **kwargs: Any) -> None:
        """忽略所有更新。"""


@dataclass(frozen=True)
class TraceHandle:
    """根 Trace 句柄。

    callbacks 交给 LangGraph/LangChain，用于自动记录模型调用；其他确定性阶段
    通过 stage() 显式记录。langfuse_trace_id 会写入 Query Log。
    """

    langfuse_trace_id: str | None
    callbacks: list[Any]
    _root: Any = None
    capture_content: bool = False

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """安全更新根 Observation。"""
        if self._root is None:
            return
        try:
            self._root.update(output=output, metadata=metadata)
        except Exception:
            logger.warning("Langfuse root observation update failed", exc_info=True)

    def record_error(self, error: Exception) -> None:
        """只记录异常类型，不把可能含敏感值的异常原文送出。"""
        if self._root is None:
            return
        try:
            self._root.update(
                level="ERROR",
                status_message=type(error).__name__,
                metadata={"error_type": type(error).__name__},
            )
        except Exception:
            logger.warning("Langfuse error observation failed", exc_info=True)


class NoopTraceRecorder:
    """Langfuse 关闭时的无副作用实现。"""

    capture_content = False

    def content(self, value: Any) -> Any:
        """默认不返回正文。"""
        return None

    @contextmanager
    def start_trace(
        self,
        *,
        business_trace_id: str,
        run_id: str,
        question: str,
        metadata: dict[str, Any] | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        tags: list[str] | None = None,
    ) -> Iterator[TraceHandle]:
        """返回不写任何外部系统的句柄。"""
        yield TraceHandle(
            langfuse_trace_id=None,
            callbacks=[],
            capture_content=False,
        )

    @contextmanager
    def stage(
        self,
        *,
        name: str,
        as_type: str = "span",
        metadata: dict[str, Any] | None = None,
        input_value: Any = None,
    ) -> Iterator[TraceObservation]:
        """返回空 Stage。"""
        yield _NoopObservation()

    def flush(self) -> None:
        """无缓冲需要刷新。"""


class LangfuseTracer:
    """Langfuse 5.x 的容错封装。

    Client 延迟创建，避免 FastAPI 或测试收集阶段在缺少凭据时失败。只有
    LANGFUSE_ENABLED=true 且公私钥都存在时才产生外部观测。
    """

    def __init__(
        self,
        *,
        client: Any | None = None,
        enabled: bool | None = None,
        capture_content: bool | None = None,
    ):
        self.capture_content = (
            settings.langfuse_capture_content
            if capture_content is None
            else capture_content
        )
        self._enabled = (
            settings.langfuse_enabled
            if enabled is None
            else enabled
        )
        self._client = client
        self._client_failed = False

    def _get_client(self):
        """按需创建 Langfuse Client；失败后本次进程降级为 no-op。"""
        if (
            not self._enabled
            or self._client_failed
            or Langfuse is None
            or not settings.langfuse_public_key
            or not settings.langfuse_secret_key
        ):
            return None
        if self._client is not None:
            return self._client
        try:
            self._client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                host=settings.langfuse_host,
                environment=settings.app_env,
                release=settings.app_version,
                tracing_enabled=True,
                mask_otel_spans=(
                    None
                    if self.capture_content
                    else _mask_sensitive_otel_spans
                ),
            )
            return self._client
        except Exception:
            self._client_failed = True
            logger.warning("Langfuse client initialization failed", exc_info=True)
            return None

    def content(self, value: Any) -> Any:
        """只有显式开启内容捕获时才返回原值。"""
        return value if self.capture_content else None

    @contextmanager
    def start_trace(
        self,
        *,
        business_trace_id: str,
        run_id: str,
        question: str,
        metadata: dict[str, Any] | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        tags: list[str] | None = None,
    ) -> Iterator[TraceHandle]:
        """开启与业务 trace_id 对齐的根 Observation。"""
        client = self._get_client()
        if client is None or CallbackHandler is None:
            with NoopTraceRecorder().start_trace(
                business_trace_id=business_trace_id,
                run_id=run_id,
                question=question,
                metadata=metadata,
                user_id=user_id,
                session_id=session_id,
                tags=tags,
            ) as handle:
                yield handle
            return

        attributes_manager = None
        try:
            langfuse_trace_id = client.create_trace_id(seed=business_trace_id)
            trace_context = {"trace_id": langfuse_trace_id}
            trace_metadata = _trace_metadata(
                business_trace_id=business_trace_id,
                run_id=run_id,
                metadata=metadata,
            )
            attributes_manager = _open_propagated_attributes(
                user_id=user_id,
                session_id=session_id,
                tags=tags or ["dchat", "ab-expert"],
                metadata=trace_metadata,
            )
            root_manager = client.start_as_current_observation(
                trace_context=trace_context,
                name="ab-expert-request",
                as_type="span",
                input=(
                    self.content({"question": question})
                    if self.capture_content
                    else {"question_length": len(question)}
                ),
                metadata=_internal_span_metadata(trace_metadata),
            )
            root = root_manager.__enter__()
        except Exception:
            _close_attributes_manager(attributes_manager)
            logger.warning("Langfuse trace start failed", exc_info=True)
            with NoopTraceRecorder().start_trace(
                business_trace_id=business_trace_id,
                run_id=run_id,
                question=question,
                metadata=metadata,
                user_id=user_id,
                session_id=session_id,
                tags=tags,
            ) as handle:
                yield handle
            return

        try:
            callbacks = [
                CallbackHandler(
                    public_key=settings.langfuse_public_key,
                    trace_context=trace_context,
                )
            ]
        except Exception:
            logger.warning(
                "Langfuse LangChain callback initialization failed",
                exc_info=True,
            )
            callbacks = []
        handle = TraceHandle(
            langfuse_trace_id=langfuse_trace_id,
            callbacks=callbacks,
            _root=root,
            capture_content=self.capture_content,
        )
        try:
            yield handle
        except BaseException:
            try:
                root_manager.__exit__(*sys.exc_info())
            except Exception:
                logger.warning("Langfuse trace close failed", exc_info=True)
            _close_attributes_manager(attributes_manager, sys.exc_info())
            raise
        else:
            try:
                root_manager.__exit__(None, None, None)
            except Exception:
                logger.warning("Langfuse trace close failed", exc_info=True)
            _close_attributes_manager(attributes_manager)

    @contextmanager
    def stage(
        self,
        *,
        name: str,
        as_type: str = "span",
        metadata: dict[str, Any] | None = None,
        input_value: Any = None,
    ) -> Iterator[TraceObservation]:
        """在当前根 Trace 下创建确定性阶段 Observation。"""
        client = self._get_client()
        if client is None:
            yield _NoopObservation()
            return
        try:
            manager = client.start_as_current_observation(
                name=name,
                as_type=as_type,
                input=input_value if self.capture_content else None,
                metadata=_internal_span_metadata(metadata or {}),
            )
            observation = manager.__enter__()
        except Exception:
            logger.warning("Langfuse stage start failed: %s", name, exc_info=True)
            yield _NoopObservation()
            return

        try:
            yield observation
        except BaseException:
            try:
                manager.__exit__(*sys.exc_info())
            except Exception:
                logger.warning(
                    "Langfuse stage close failed: %s",
                    name,
                    exc_info=True,
                )
            raise
        else:
            try:
                manager.__exit__(None, None, None)
            except Exception:
                logger.warning(
                    "Langfuse stage close failed: %s",
                    name,
                    exc_info=True,
                )

    def flush(self) -> None:
        """尽力刷新异步上报缓冲。"""
        client = self._get_client()
        if client is None:
            return
        try:
            client.flush()
        except Exception:
            logger.warning("Langfuse flush failed", exc_info=True)


def _trace_metadata(
    *,
    business_trace_id: str,
    run_id: str,
    metadata: dict[str, Any] | None,
) -> dict[str, str]:
    """把传播元数据限制为字符串，符合 Langfuse v4/v5 约束。"""
    values = {
        "run_id": run_id,
        "business_trace_id": business_trace_id,
        **(metadata or {}),
    }
    return {
        str(key): str(value)[:200]
        for key, value in values.items()
        if value is not None
    }


def _internal_span_metadata(
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """标记项目内部安全 Span，供导出场脱敏钩子保留统计信息。"""
    return {
        **metadata,
        _INTERNAL_SPAN_MARKER: True,
    }


def _open_propagated_attributes(
    *,
    user_id: str | None,
    session_id: str | None,
    tags: list[str],
    metadata: dict[str, str],
):
    """开启 Langfuse 官方属性传播，而非直接修改 Trace 对象。"""
    if propagate_attributes is None:
        return None
    manager = propagate_attributes(
        trace_name="ab-expert-request",
        user_id=user_id,
        session_id=session_id,
        tags=tags,
        metadata=metadata,
    )
    manager.__enter__()
    return manager


def _close_attributes_manager(
    manager,
    exc_info: tuple | None = None,
) -> None:
    """安全关闭 propagate_attributes Context Manager。"""
    if manager is None:
        return
    try:
        if exc_info is None:
            manager.__exit__(None, None, None)
        else:
            manager.__exit__(*exc_info)
    except Exception:
        logger.warning("Langfuse attribute context close failed", exc_info=True)


def _mask_sensitive_otel_spans(*, params):
    """在导出场删除 LangChain/第三方 Span 的原始输入输出。

    项目显式创建的 Span 带有内部安全标记，且已按 capture_content 控制内容；
    LangChain Callback 自动生成的 generation/tool/agent Span 没有该标记，
    因此删除其 input/output，但保留 model、usage、cost、耗时和 metadata。
    """
    from langfuse.types import (
        MaskOtelSpansResult,
        OtelSpanPatch,
    )

    patches = {}
    for identifier, span in params.spans.items():
        marker_value = span.attributes.get(
            f"langfuse.observation.metadata.{_INTERNAL_SPAN_MARKER}",
        )
        flattened_metadata = str(
            span.attributes.get("langfuse.observation.metadata", "")
        )
        if (
            marker_value is True
            or str(marker_value).lower() in {"true", "1"}
            or _INTERNAL_SPAN_MARKER in flattened_metadata
        ):
            continue
        delete_attributes = tuple(
            key
            for key in _CONTENT_ATTRIBUTE_KEYS
            if key in span.attributes
        )
        if delete_attributes:
            patches[identifier] = OtelSpanPatch(
                delete_attributes=delete_attributes,
            )
    if not patches:
        return None
    return MaskOtelSpansResult(span_patches=patches)
