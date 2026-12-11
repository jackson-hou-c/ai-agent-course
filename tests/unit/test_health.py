from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.health import router as health_router


def build_health_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(health_router, prefix="/api/v1")
    return app


def test_health_endpoint_returns_service_metadata() -> None:
    with TestClient(build_health_test_app()) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"]
    assert response.json()["settings_loaded"] is True
    assert "source" not in response.json()
    assert "database_url" not in response.json()
    assert "app_api_key" not in response.json()
