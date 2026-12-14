"""离线验证 C5 DChat Adapter 的正式请求体、回调与普通消息兜底。

测试使用 ``httpx.MockTransport`` 模拟 DChat，不访问网络，不依赖真实
client secret。重点检查三件事：

1. start/finish 使用官方 ``events[]`` 结构；
2. start 返回气泡 ID 后先执行持久化回调；
3. 流式接口失败时调用 ``/v1/message.create``，并检查业务 code。
"""

import json

import pytest
from httpx import MockTransport, Request, Response

from app.ab_expert.api.dchat import webhook_token_matches
from app.ab_expert.services.dchat_service import HttpDChatClient


def dchat_client(handler) -> HttpDChatClient:
    """构造使用测试 Transport 和显式假凭据的 DChat Client。"""
    return HttpDChatClient(
        base_url="https://dchat.test",
        bot_id="bot-1",
        client_id="client-id",
        client_secret="client-secret",
        transport=MockTransport(handler),
    )


def test_webhook_token_comparison_supports_non_ascii_tokens() -> None:
    """中文或全角字符 Token 不应在鉴权阶段触发 TypeError。"""
    token = "测试环境-知识库小专家-令牌！"

    assert webhook_token_matches(token, token) is True
    assert webhook_token_matches("错误的令牌", token) is False
    assert webhook_token_matches("", token) is False
    assert webhook_token_matches(None, token) is False


@pytest.mark.asyncio
async def test_stream_reply_uses_events_and_persists_started_stream_id() -> None:
    requests: list[dict] = []
    started_ids: list[str] = []

    async def handler(request: Request) -> Response:
        body = json.loads(request.content)
        requests.append(body)
        if "session_init" in body:
            return Response(
                200,
                json={"code": 0, "data": {"message_unique_id": "stream-1"}},
            )
        return Response(200, json={"code": 0})

    async def remember_stream(stream_id: str) -> None:
        started_ids.append(stream_id)

    client = dchat_client(handler)
    result = await client.send_reply(
        channel_id="channel-1",
        message_key="message-1",
        text="最终答案",
        message_unique_id=None,
        on_stream_started=remember_stream,
    )

    assert started_ids == ["stream-1"]
    assert result.message_unique_id == "stream-1"
    assert result.fallback_used is False
    assert requests[0]["session_init"] == {
        "receive_id": "channel-1",
        "receive_id_type": "CHANNEL",
        "question_msg_key": "message-1",
        "reply_msg_key": "message-1",
    }
    assert requests[0]["events"][0]["type"] == "text_delta"
    assert requests[1]["message_unique_id"] == "stream-1"
    assert requests[1]["events"][0]["chunk"] == "最终答案"
    assert requests[1]["is_end"] is True


@pytest.mark.asyncio
async def test_stream_failure_falls_back_to_group_message() -> None:
    paths: list[str] = []

    async def handler(request: Request) -> Response:
        paths.append(request.url.path)
        if request.url.path == "/v3/message.stream_publish":
            return Response(503, json={"code": 50001, "message": "unavailable"})
        body = json.loads(request.content)
        assert body == {
            "vchannel_id": "channel-fallback",
            "text": "兜底答案",
            "markdown": True,
        }
        assert "username" not in body
        return Response(200, json={"code": 0, "result": {"trace_id": "trace-1"}})

    result = await dchat_client(handler).send_reply(
        channel_id="channel-fallback",
        message_key="message-fallback",
        text="兜底答案",
        message_unique_id=None,
    )

    assert paths == ["/v3/message.stream_publish", "/v1/message.create"]
    assert result.success is True
    assert result.fallback_used is True
    assert result.message_unique_id is None
    assert result.fallback_trace_id == "trace-1"


@pytest.mark.asyncio
async def test_http_200_with_nonzero_business_code_is_not_success() -> None:
    async def handler(request: Request) -> Response:
        if request.url.path == "/v3/message.stream_publish":
            return Response(200, json={"code": 40001, "message": "failed"})
        return Response(200, json={"code": 0, "result": {"trace_id": "trace-2"}})

    result = await dchat_client(handler).send_reply(
        channel_id="channel-1",
        message_key="message-1",
        text="答案",
        message_unique_id=None,
    )

    assert result.fallback_used is True
    assert result.fallback_trace_id == "trace-2"
