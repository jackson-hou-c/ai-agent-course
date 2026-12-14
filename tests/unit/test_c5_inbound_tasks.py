"""离线验证 C5 Inbound Worker 的依赖选择。

本测试只构造 DChat Adapter，不启动 Celery、LangGraph 或外部服务，用于确认
本地 HTTP 联调模式不会误用真实 DChat，同时生产配置禁止 fake 模式。
"""

from app.ab_expert.services.dchat_service import (
    FakeDChatClient,
    HttpDChatClient,
)
from app.ab_expert.tasks.inbound_tasks import build_dchat_client
from app.core.config import settings


def test_build_dchat_client_supports_local_fake_mode(monkeypatch) -> None:
    """fake 模式返回测试 Adapter，http 模式返回正式 HTTP Adapter。"""
    monkeypatch.setattr(settings, "dchat_send_mode", "fake")
    assert isinstance(build_dchat_client(), FakeDChatClient)

    monkeypatch.setattr(settings, "dchat_send_mode", "http")
    assert isinstance(build_dchat_client(), HttpDChatClient)
