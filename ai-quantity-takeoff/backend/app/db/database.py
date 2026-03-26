"""
非同期PostgreSQLデータベース接続モジュール
asyncpg + SQLAlchemy 2.0 + GeoAlchemy2
"""

import os
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base

# ベースクラス
Base = declarative_base()

# データベースURL
# Docker環境(db)とローカル環境(localhost)を自動判別
default_db_url = "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db"
if os.environ.get("OS") == "Windows_NT" or not os.path.exists("/.dockerenv"):
     # ローカル開発環境(Windows/Mac)と判断
     default_db_url = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db"

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    default_db_url
)

# 非同期エンジン
engine = create_async_engine(
    DATABASE_URL,
    echo=False,  # SQLログを出力（デバッグ用）
    future=True,
    pool_pre_ping=True,  # 接続の健全性チェック
    pool_size=10,
    max_overflow=20
)

# セッションメーカー
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI依存性注入用のデータベースセッション取得関数
    
    Usage:
        @app.get("/items")
        async def get_items(db: AsyncSession = Depends(get_db)):
            result = await db.execute(select(Item))
            return result.scalars().all()
    """
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        # async with が自動的にセッションをクローズするため、
        # 明示的な close() は不要（二重クローズを防ぐ）


async def init_db():
    """
    データベースの初期化（テーブル作成）
    """
    async with engine.begin() as conn:
        # 全てのテーブルを作成
        await conn.run_sync(Base.metadata.create_all)
    
    print("✓ Database initialized")


async def close_db():
    """
    データベース接続のクローズ
    """
    await engine.dispose()
    print("✓ Database connection closed")
