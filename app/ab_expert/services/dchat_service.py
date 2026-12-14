"""DChat 消息发送 Adapter、正式 HTTP 契约和测试替身。

本模块只负责把一轮最终答案安全地投递到 DChat，不参与 Graph 路由、RAG 或
数据库业务状态判断。正式发送优先使用 ``/v3/message.stream_publish``：

* 首次调用 start，创建一个用户可见的流式气泡；
* start 返回 ``message_unique_id`` 后立即交给上层持久化；
* 使用同一个 ID 调用 finish，把最终答案写入同一气泡；
* 流式接口发生 HTTP 或业务错误时，退回 ``/v1/message.create`` 群发。

发送 Adapter 不把异常原文直接返回给用户，也不记录 client secret。能否把
工单标记为已回复由上层处理服务决定，Adapter 只返回真实投递结果。
"""

import base64
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import settings

StreamStartedCallback = Callable[[str], Awaitable[None]]


class DChatAPIError(RuntimeError):
    """DChat HTTP 状态或响应业务码不符合成功约定。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        api_code: Any = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.api_code = api_code


class DChatStreamConflict(DChatAPIError):
    """流式气泡已失效或冲突，需要重新 start 后 finish。

    原始接入资料约定 HTTP 409 或业务码 30017 属于此类冲突。这里单独建模，
    避免把所有 4xx/5xx 都误判为同一种可恢复情况。
    """


@dataclass(frozen=True)
class DchatSendResult:
    """DChat 最终消息发送结果。

    ``message_unique_id`` 只在流式发送成功时存在。普通消息兜底没有流式气泡
    ID，使用 ``fallback_trace_id`` 记录 DChat 返回的发送 Trace。
    """

    message_unique_id: str | None
    success: bool
    fallback_used: bool = False
    fallback_trace_id: str | None = None


class DChatClient(Protocol):
    """DChat 出站发送协议。"""

    async def send_reply(
        self,
        *,
        channel_id: str,
        message_key: str,
        text: str,
        message_unique_id: str | None,
        on_stream_started: StreamStartedCallback | None = None,
    ) -> DchatSendResult:
        """发送一条用户可见回复。

        ``on_stream_started`` 是 start 成功后的持久化回调。生产实现必须在
        finish 之前等待回调完成，这样 Worker 崩溃后可以复用已创建气泡。
        """


class HttpDChatClient:
    """基于 DChat OpenAPI 的正式发送实现。"""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        bot_id: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = (base_url or settings.dchat_base_url).rstrip("/")
        self.bot_id = bot_id or settings.dchat_bot_id
        self.client_id = client_id or settings.dchat_client_id
        self.client_secret = client_secret or settings.dchat_client_secret
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def send_reply(
        self,
        *,
        channel_id: str,
        message_key: str,
        text: str,
        message_unique_id: str | None,
        on_stream_started: StreamStartedCallback | None = None,
    ) -> DchatSendResult:
        """优先写回已有气泡，否则创建气泡；失败时走普通消息兜底。"""
        self._validate_configuration()

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            trust_env=False,
            transport=self.transport,
        ) as client:
            stream_id = message_unique_id
            if stream_id is None:
                try:
                    stream_id = await self._start(
                        client=client,
                        channel_id=channel_id,
                        message_key=message_key,
                    )
                except (httpx.HTTPError, DChatAPIError) as exc:
                    return await self._fallback_reply(
                        client=client,
                        channel_id=channel_id,
                        text=text,
                        stream_error=exc,
                    )
                if on_stream_started is not None:
                    await on_stream_started(stream_id)
            elif on_stream_started is not None:
                await on_stream_started(stream_id)

            try:
                await self._finish(
                    client=client,
                    message_unique_id=stream_id,
                    text=text,
                )
            except DChatStreamConflict:
                # 已有占坑可能已结束。按正式资料重新 start 一条新流，并优先
                # 持久化新 ID；如果第二次仍失败，再由外层走普通消息兜底。
                try:
                    stream_id = await self._start(
                        client=client,
                        channel_id=channel_id,
                        message_key=message_key,
                    )
                    if on_stream_started is not None:
                        await on_stream_started(stream_id)
                    await self._finish(
                        client=client,
                        message_unique_id=stream_id,
                        text=text,
                    )
                except (httpx.HTTPError, DChatAPIError) as exc:
                    return await self._fallback_reply(
                        client=client,
                        channel_id=channel_id,
                        text=text,
                        stream_error=exc,
                    )
            except (httpx.HTTPError, DChatAPIError) as exc:
                return await self._fallback_reply(
                    client=client,
                    channel_id=channel_id,
                    text=text,
                    stream_error=exc,
                )

        return DchatSendResult(
            message_unique_id=stream_id,
            success=True,
        )

    def _validate_configuration(self) -> None:
        missing = [
            name
            for name, value in (
                ("DCHAT_BASE_URL", self.base_url),
                ("DCHAT_BOT_ID", self.bot_id),
                ("DCHAT_CLIENT_ID", self.client_id),
                ("DCHAT_CLIENT_SECRET", self.client_secret),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(f"DChat 配置缺失: {', '.join(missing)}")

    def _headers(self) -> dict[str, str]:
        """生成 Basic Auth 和 BotUser 身份 Header。

        Header 只在单次请求内部构造，不写入日志、异常消息或数据库。
        """
        credentials = f"{self.client_id}:{self.client_secret}".encode()
        token = base64.b64encode(credentials).decode()
        return {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json;charset=utf-8",
            "X-Bot-Type": "bot_user",
            "X-Bot-Id": self.bot_id,
        }

    async def _start(
        self,
        *,
        client: httpx.AsyncClient,
        channel_id: str,
        message_key: str,
    ) -> str:
        """调用流式接口 start，并返回 DChat 创建的气泡 ID。"""
        response = await client.post(
            f"{self.base_url}/v3/message.stream_publish",
            headers=self._headers(),
            json={
                "session_init": {
                    "receive_id": channel_id,
                    "receive_id_type": "CHANNEL",
                    "question_msg_key": message_key,
                    "reply_msg_key": message_key,
                },
                "events": [
                    {
                        "type": "text_delta",
                        "chunk": "",
                        "replace": True,
                    }
                ],
                "is_end": False,
            },
        )
        payload = self._require_success(response)
        message_id = self._find_value(
            payload,
            ("message_unique_id", "message_id", "stream_id"),
        )
        if not message_id:
            raise DChatAPIError("DChat start 未返回 message_unique_id")
        return str(message_id)

    async def _finish(
        self,
        *,
        client: httpx.AsyncClient,
        message_unique_id: str,
        text: str,
    ) -> None:
        """在指定流式气泡中写入最终答案并结束流。"""
        response = await client.post(
            f"{self.base_url}/v3/message.stream_publish",
            headers=self._headers(),
            json={
                "message_unique_id": message_unique_id,
                "events": [
                    {
                        "type": "text_delta",
                        "chunk": text,
                        "replace": True,
                    }
                ],
                "is_end": True,
            },
        )
        self._require_success(response)

    async def _fallback_reply(
        self,
        *,
        client: httpx.AsyncClient,
        channel_id: str,
        text: str,
        stream_error: Exception,
    ) -> DchatSendResult:
        """流式路径失败后调用普通群消息接口。

        群消息请求体不能带顶层 username，否则 DChat 会把它识别成私信。
        如果兜底也失败，抛出新的 RuntimeError 并链接流式异常，交给 Celery
        做有限重试；异常不包含认证 Header 或原始用户问题。
        """
        response = await client.post(
            f"{self.base_url}/v1/message.create",
            headers=self._headers(),
            json={
                "vchannel_id": channel_id,
                "text": text,
                "markdown": True,
            },
        )
        try:
            payload = self._require_success(response)
        except (httpx.HTTPError, DChatAPIError) as fallback_error:
            raise RuntimeError(
                "DChat 流式发送和普通消息兜底均失败"
            ) from fallback_error

        trace_id = self._find_value(
            payload,
            ("trace_id", "message_id", "message_key"),
        )
        return DchatSendResult(
            message_unique_id=None,
            success=True,
            fallback_used=True,
            fallback_trace_id=str(trace_id) if trace_id else None,
        )

    def _require_success(self, response: httpx.Response) -> dict[str, Any]:
        """同时校验 HTTP 状态和 DChat 顶层业务 code。

        仅看到 HTTP 200 不足以证明发送成功，这是 DChat 接入资料明确指出的
        易错点。HTTP 409 和业务码 30017 转为可恢复的流冲突，其他非零业务码
        转为普通 Adapter 异常。
        """
        payload = self._json_object(response)
        api_code = payload.get("code")

        if response.status_code == 409:
            raise DChatStreamConflict(
                "DChat 流式气泡冲突",
                status_code=response.status_code,
                api_code=api_code,
            )
        if api_code == 30017:
            raise DChatStreamConflict(
                "DChat 流式气泡已失效",
                status_code=response.status_code,
                api_code=api_code,
            )
        if response.status_code >= 400:
            raise DChatAPIError(
                f"DChat 返回 HTTP {response.status_code}",
                status_code=response.status_code,
                api_code=api_code,
            )
        if api_code not in (None, 0, "0"):
            raise DChatAPIError(
                "DChat 返回非零业务码",
                status_code=response.status_code,
                api_code=api_code,
            )
        return payload

    def _json_object(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise DChatAPIError(
                "DChat 响应不是合法 JSON",
                status_code=response.status_code,
            ) from exc
        if not isinstance(payload, dict):
            raise DChatAPIError(
                "DChat 响应结构不是 JSON Object",
                status_code=response.status_code,
            )
        return payload

    def _find_value(
        self,
        payload: dict[str, Any],
        keys: tuple[str, ...],
    ) -> Any:
        """兼容 DChat 将字段放在顶层、data 或 result 的响应差异。"""
        for container in (
            payload,
            payload.get("data"),
            payload.get("result"),
        ):
            if not isinstance(container, dict):
                continue
            for key in keys:
                if container.get(key):
                    return container[key]
        return None


class FakeDChatClient:
    """测试用 DChat Client，记录发送而不访问任何外部服务。"""

    def __init__(self):
        self.messages: list[dict[str, str]] = []

    async def send_reply(
        self,
        *,
        channel_id: str,
        message_key: str,
        text: str,
        message_unique_id: str | None,
        on_stream_started: StreamStartedCallback | None = None,
    ) -> DchatSendResult:
        stream_id = (
            message_unique_id
            or f"fake-stream-{len(self.messages) + 1}"
        )
        if on_stream_started is not None:
            await on_stream_started(stream_id)
        self.messages.append(
            {
                "channel_id": channel_id,
                "message_key": message_key,
                "text": text,
                "message_unique_id": stream_id,
            }
        )
        return DchatSendResult(
            message_unique_id=stream_id,
            success=True,
        )
