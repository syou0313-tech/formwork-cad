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

# API の接続の上限。漏れを隠すだけなので増やさない（2026-11-05 接続枯渇の修正）。
POOL_SIZE = 5
MAX_OVERFLOW = 10

# 接続ごとの安全網。プールの枠は回復させないが、開いたままの取引が行ロックや
# VACUUM を止め続けることを防ぐ。Celery と heavy_engine には掛からない。
# 値の根拠（2026-11-05 合成 5 階 785 部材で実測）: API の最長の単文は静止時 6.77 秒、
# 再計算の走行中でも 15.92 秒（いずれも /calculation-scope）、行ロック待ちは最長 3.29 秒。
# idle は取引を開いたまま放置された接続の回収用で、AI の応答待ち（member_schedules）は
# 取引を閉じてから待つ。
_API_CONNECT_ARGS = {
    "server_settings": {
        "idle_in_transaction_session_timeout": "300000",
        "statement_timeout": "60000",
        "lock_timeout": "15000",
    }
}

engine = create_async_engine(
    DATABASE_URL,
    echo=settings.SQL_ECHO,
    pool_size=POOL_SIZE,
    max_overflow=MAX_OVERFLOW,
    # 枯渇時は 30 秒待たせず、早めに 503 を返す（core/error_handlers.py）
    pool_timeout=10,
    pool_pre_ping=True,
    pool_recycle=1800,
    connect_args=_API_CONNECT_ARGS,
    execution_options={"isolation_level": "REPEATABLE READ"},
)

# Heavy Lane Engine (Limited Concurrency) — SERIALIZABLE で計算値の競合を防止
heavy_engine = create_async_engine(
    DATABASE_URL,
    echo=settings.SQL_ECHO,
    pool_size=5,
    max_overflow=2,
    pool_timeout=30,
    execution_options={"isolation_level": "SERIALIZABLE"},
)

# セッションファクトリ
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
heavy_session_maker = async_sessionmaker(heavy_engine, class_=AsyncSession, expire_on_commit=False)

# 裏の形状更新用。派生値を最新の入力から作り直すだけなので、スナップショットの一貫性より、
# 利用者の保存を 40001 で失敗させないことを優先して READ COMMITTED にする。
# 別エンジンにする理由: engine.execution_options(isolation_level=...) では engine の
# 作成時の REPEATABLE READ が勝つ（実測）。枠も member_geometry_refresh.MAX_CONCURRENT と
# 揃えて分けるので、裏の処理が API の接続を使い切ることもない。
BACKGROUND_POOL_SIZE = 2
background_engine = create_async_engine(
    DATABASE_URL,
    echo=settings.SQL_ECHO,
    pool_size=BACKGROUND_POOL_SIZE,
    max_overflow=0,
    pool_timeout=30,
    pool_pre_ping=True,
    pool_recycle=1800,
    connect_args=_API_CONNECT_ARGS,
    execution_options={"isolation_level": "READ COMMITTED"},
)
background_session_maker = async_sessionmaker(
    background_engine, class_=AsyncSession, expire_on_commit=False,
)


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
