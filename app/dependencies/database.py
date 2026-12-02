from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal


# class MockDBSession:
#     async def execute(self, sql: str) -> str:
#         return f"执行 SQL：{sql}"

#     async def close(self):
#         print("关闭 MockDBSession")


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()