import os

import pytest
import requests

pytestmark = pytest.mark.e2e


BASE_URL = os.getenv("TEST_API_BASE_URL", "http://127.0.0.1:8000")


def test_chat_api_smoke() -> None:
    payload = {
        "messages": [
            {
                "role": "system",
                "content": "你是一个专业 AI 助手",
            },
            {
                "role": "user",
                "content": "什么是 AI Agent？",
            },
        ],
        "model": "deepseek-chat",
        "temperature": 0.7,
        "stream": False,
        "session_id": "c_10001",
        "user_id": "u_10001",
        "metadata": {
            "client": "python-requests",
        },
    }

    response = requests.post(
        f"{BASE_URL}/api/v1/chat",
        json=payload,
        timeout=10,
    )

    assert response.status_code == 200
