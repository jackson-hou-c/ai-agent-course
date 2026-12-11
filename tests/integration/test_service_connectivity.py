import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_INTEGRATION_TESTS") != "1",
        reason="set RUN_INTEGRATION_TESTS=1 after starting docker compose",
    ),
]


@pytest.mark.asyncio
async def test_postgres_accepts_connections() -> None:
    import asyncpg

    from app.core.config import settings

    database_dsn = settings.database_url.replace(
        "postgresql+asyncpg://",
        "postgresql://",
        1,
    )
    connection = await asyncpg.connect(database_dsn)

    try:
        assert await connection.fetchval("SELECT 1") == 1
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_redis_accepts_connections() -> None:
    from redis.asyncio import Redis

    from app.core.config import settings

    redis = Redis.from_url(settings.redis_url)

    try:
        assert await redis.ping() is True
    finally:
        await redis.aclose()


def test_elasticsearch_is_reachable() -> None:
    import httpx

    from app.core.config import settings

    response = httpx.get(
        f"{settings.elasticsearch_url.rstrip('/')}/_cluster/health",
        timeout=5,
    )

    assert response.status_code == 200
    assert response.json()["status"] in {"green", "yellow"}
