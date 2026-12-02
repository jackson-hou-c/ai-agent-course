from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

# 异步数据库引擎
engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,#如果 debug 是 true，会打印 SQL。
    pool_pre_ping=True,#连接池使用连接前先检查连接是否可用
)

# 创建一个新的数据库 Session
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)