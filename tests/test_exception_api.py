import os

import pytest
import requests

pytestmark = pytest.mark.e2e

BASE_URL = os.getenv("TEST_API_BASE_URL", "http://127.0.0.1:8000")


def test_missing_api_key() -> None:
    response = requests.post(
        f"{BASE_URL}/api/v1/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "什么是 AI Agent？"
                }
            ],
            "model": "deepseek-chat",
            "temperature": 0.7,
            "stream": False,
        },
        timeout=10,
    )

    assert response.status_code == 401


def test_validation_error() -> None:
    response = requests.post(
        f"{BASE_URL}/api/v1/chat",
        headers={
            "x-api-key": "dev-api-key-123",
            "x-user-id": "u_10001",
            "x-username": "dawei",
        },
        json={
            "messages": [],
            "model": "deepseek-chat",
            "temperature": 3,
            "stream": False,
        },
        timeout=10,
    )

    assert response.status_code == 422


def test_business_error() -> None:
    response = requests.post(
        f"{BASE_URL}/api/v1/chat",
        headers={
            "x-api-key": "dev-api-key-123",
            "x-user-id": "u_10001",
            "x-username": "dawei",
        },
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "触发业务异常"
                }
            ],
            "model": "deepseek-chat",
            "temperature": 0.7,
            "stream": False,
        },
        timeout=10,
    )

    assert response.status_code == 400


def test_system_error() -> None:
    response = requests.get(
        f"{BASE_URL}/api/v1/system-error-demo",
        timeout=10,
    )

    assert response.status_code == 500
