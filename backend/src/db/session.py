"""
データベースセッション管理
"""
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config import settings

# 非同期エンジン作成 (Default Lane)
DATABASE_URL = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
engine = create_async_engine(DATABASE_URL, echo=settings.DEBUG)

# Heavy Lane Engine (Limited Concurrency)
heavy_engine = create_async_engine(
    DATABASE_URL, 
    echo=settings.DEBUG,
    pool_size=5,        # Increased from 2 to prevent timeouts
    max_overflow=2,     # Queuing happens at application level (or fails fast)
    pool_timeout=30     # Wait up to 30s for a slot
)

# セッションファクトリ
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
heavy_session_maker = async_sessionmaker(heavy_engine, class_=AsyncSession, expire_on_commit=False)


@asynccontextmanager
async def get_db_session():
    """データベースセッションを取得 (Default Lane)"""
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise

@asynccontextmanager
async def get_heavy_db_session():
    """データベースセッションを取得 (Heavy Lane)"""
    async with heavy_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
