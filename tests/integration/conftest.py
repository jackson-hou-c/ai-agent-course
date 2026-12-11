"""外部服务集成测试的共享 Fixture 和显式启用开关。"""

import os
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings


def pytest_collection_modifyitems(config, items):
    if os.getenv("RUN_INTEGRATION_TESTS") == "1":
        return

    skip = pytest.mark.skip(
        reason="set RUN_INTEGRATION_TESTS=1 after starting docker compose"
    )
    for item in items:
        if item.get_closest_marker("integration") is not None:
            item.add_marker(skip)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    """为每个测试创建隔离会话。

    Service 内部会正常执行 commit。测试 Fixture 在数据库连接外再包一层
    事务，因此这些 commit 只提交 Savepoint，测试结束后外层事务统一回滚，
    不会把测试数据留在开发库中。
    """
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    async with engine.connect() as connection:
        outer_transaction = await connection.begin()
        session_factory = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        async with session_factory() as session:
            yield session

        if outer_transaction.is_active:
            await outer_transaction.rollback()

    await engine.dispose()
