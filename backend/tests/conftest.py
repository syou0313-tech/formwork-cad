"""
テスト設定・フィクスチャ
"""
from typing import AsyncGenerator
from uuid import uuid4

import sys
from pathlib import Path

# Add backend directory to sys.path to allow imports from src
sys.path.append(str(Path(__file__).parent.parent))

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy import text

from src.api.deps import get_db
from src.config import settings
from src.core.rate_limit import limiter
from src.core.security import create_access_token, get_password_hash
from src.db.models import Base, Organization, User
from src.main import app

# レートリミッタはテスト全体で無効化する
# （全テストが同一クライアントIP扱いのため、login 10回/分等が累積発火して
#  無関係なテストを壊す。レートリミット自体の検証テストだけが一時的に有効化する）
limiter.enabled = False

# テスト用データベースURL (インメモリSQLiteは空間演算未対応のため、PostgreSQL使用推奨)
# 実際のテストではテスト用DBを使用
# 環境変数で既に formwork_test が指定されている場合、二重置換を防ぐ
if "formwork_test" in settings.DATABASE_URL:
    TEST_DATABASE_URL = settings.DATABASE_URL
else:
    TEST_DATABASE_URL = settings.DATABASE_URL.replace("formwork", "formwork_test")


# ============================================================
# Database Fixtures
# ============================================================

@pytest_asyncio.fixture(scope="function")
async def async_db_engine():
    """テスト用非同期DBエンジン"""
    print("DEBUG_FIXTURE: Setting up async_db_engine...", flush=True)
    async_url = TEST_DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    
    # Remove StaticPool to prevent connection starvation/deadlocks
    engine = create_async_engine(
        async_url,
        echo=False,
    )

    async with engine.begin() as conn:
        print("DEBUG_FIXTURE: Creating extensions/tables...", flush=True)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
        await conn.run_sync(Base.metadata.create_all)
        print("DEBUG_FIXTURE: Tables created.", flush=True)

    yield engine

    print("DEBUG_FIXTURE: Tearing down async_db_engine...", flush=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    
    await engine.dispose()
    print("DEBUG_FIXTURE: Engine disposed.", flush=True)


@pytest_asyncio.fixture(scope="function")
async def async_db_session(async_db_engine) -> AsyncGenerator[AsyncSession, None]:
    """テスト用非同期DBセッション"""
    print("DEBUG_FIXTURE: Creating session...", flush=True)
    async_session_maker = async_sessionmaker(
        async_db_engine,
        class_=AsyncSession,
        expire_on_commit=False
    )

    async with async_session_maker() as session:
        yield session
        print("DEBUG_FIXTURE: Rolling back session...", flush=True)
        await session.rollback()


@pytest_asyncio.fixture(scope="function")
async def async_session_factory(async_db_engine):
    """セッション工場そのもの（TaskProgressReporter 等、別セッションを自作する対象のテスト用）"""
    return async_sessionmaker(async_db_engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture(scope="function")
async def client(async_db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """テスト用HTTPクライアント（DBセッション注入）"""

    async def override_get_db():
        yield async_db_session

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


# ============================================================
# Test Data Fixtures
# ============================================================

@pytest_asyncio.fixture
async def test_organization(async_db_session: AsyncSession) -> Organization:
    """テスト用組織"""
    org = Organization(
        id=uuid4(),
        name="テスト株式会社",
        slug=f"test-org-{uuid4()}",
    )
    async_db_session.add(org)
    await async_db_session.commit()
    await async_db_session.refresh(org)
    return org


@pytest_asyncio.fixture
async def test_user(async_db_session: AsyncSession, test_organization: Organization) -> User:
    """テスト用ユーザー (owner)"""
    user = User(
        id=uuid4(),
        organization_id=test_organization.id,
        email=f"owner-{uuid4()}@test.com",
        hashed_password=get_password_hash("password123"),
        full_name="テストオーナー",
        role="owner",
    )
    async_db_session.add(user)
    await async_db_session.commit()
    await async_db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def test_member_user(async_db_session: AsyncSession, test_organization: Organization) -> User:
    """テスト用ユーザー (member)"""
    user = User(
        id=uuid4(),
        organization_id=test_organization.id,
        email=f"member-{uuid4()}@test.com",
        hashed_password=get_password_hash("password123"),
        full_name="テストメンバー",
        role="member",
    )
    async_db_session.add(user)
    await async_db_session.commit()
    await async_db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def other_organization(async_db_session: AsyncSession) -> Organization:
    """別組織 (IDOR テスト用)"""
    org = Organization(
        id=uuid4(),
        name="他社株式会社",
        slug=f"other-org-{uuid4()}",
    )
    async_db_session.add(org)
    await async_db_session.commit()
    await async_db_session.refresh(org)
    return org


@pytest_asyncio.fixture
async def other_user(async_db_session: AsyncSession, other_organization: Organization) -> User:
    """別組織のユーザー (IDOR テスト用)"""
    user = User(
        id=uuid4(),
        organization_id=other_organization.id,
        email=f"other-{uuid4()}@other.com",
        hashed_password=get_password_hash("password123"),
        full_name="他社ユーザー",
        role="owner",
    )
    async_db_session.add(user)
    await async_db_session.commit()
    await async_db_session.refresh(user)
    return user


# ============================================================
# Auth Helper Fixtures
# ============================================================

@pytest_asyncio.fixture
def auth_cookies(test_user: User):
    """認証済みCookie"""
    access_token = create_access_token(
        user_id=test_user.id,
        organization_id=test_user.organization_id,
        role=test_user.role,
    )
    return {"access_token": access_token}


@pytest_asyncio.fixture
def member_auth_cookies(test_member_user: User):
    """メンバー認証Cookie"""
    access_token = create_access_token(
        user_id=test_member_user.id,
        organization_id=test_member_user.organization_id,
        role=test_member_user.role,
    )
    return {"access_token": access_token}


@pytest_asyncio.fixture
def other_auth_cookies(other_user: User):
    """別組織ユーザーの認証Cookie (IDOR テスト用)"""
    access_token = create_access_token(
        user_id=other_user.id,
        organization_id=other_user.organization_id,
        role=other_user.role,
    )
    return {"access_token": access_token}
