"""
データベースセッション管理

分離レベル設定:
- Default Lane: REPEATABLE READ（ファントムリード防止）
- Heavy Lane: SERIALIZABLE（積算計算の同時実行による値破損を防止）
- get_serializable_session(): 最高分離が必要な単発トランザクション用
"""
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config import settings

# 非同期エンジン作成 (Default Lane) — REPEATABLE READ でファントムリードを防止
DATABASE_URL = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
engine = create_async_engine(
    DATABASE_URL,
    echo=settings.DEBUG,
    execution_options={"isolation_level": "REPEATABLE READ"},
)

# Heavy Lane Engine (Limited Concurrency) — SERIALIZABLE で計算値の競合を防止
heavy_engine = create_async_engine(
    DATABASE_URL,
    echo=settings.DEBUG,
    pool_size=5,
    max_overflow=2,
    pool_timeout=30,
    execution_options={"isolation_level": "SERIALIZABLE"},
)

# セッションファクトリ
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
heavy_session_maker = async_sessionmaker(heavy_engine, class_=AsyncSession, expire_on_commit=False)


@asynccontextmanager
async def get_db_session():
    """データベースセッションを取得 (Default Lane / REPEATABLE READ)"""
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_heavy_db_session():
    """データベースセッションを取得 (Heavy Lane / SERIALIZABLE)"""
    async with heavy_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_serializable_session():
    """SERIALIZABLE 分離レベルで単発トランザクションを実行する

    同時積算計算リクエストが部材データを互いに破壊しないよう保証する。
    デフォルトの heavy_session_maker では pool 枯渇が起きうる長時間処理向け。
    """
    serializable_maker = async_sessionmaker(
        engine.execution_options(isolation_level="SERIALIZABLE"),
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with serializable_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
