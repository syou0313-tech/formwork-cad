"""
pytest設定とフィクスチャ
"""
import pytest
import asyncio
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool
from uuid import uuid4

from app.db.database import Base
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab


# テスト用データベースURL
TEST_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db_test"


@pytest.fixture(scope="session")
def event_loop():
    """イベントループのフィクスチャ"""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
async def engine():
    """テスト用データベースエンジン"""
    engine = create_async_engine(
        TEST_DATABASE_URL,
        echo=False,
        poolclass=NullPool,
    )
    
    # テーブルを作成
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    yield engine
    
    # クリーンアップ
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    
    await engine.dispose()


@pytest.fixture
async def test_db(engine) -> AsyncGenerator[AsyncSession, None]:
    """テスト用データベースセッション"""
    async_session = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    
    async with async_session() as session:
        # トランザクション開始
        async with session.begin():
            yield session
            # テスト後にロールバック
            await session.rollback()


@pytest.fixture
def test_project_id():
    """テスト用プロジェクトID"""
    return uuid4()
