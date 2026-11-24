"""
テスト設定・フィクスチャ
"""
import os
import importlib.util
import time
from typing import AsyncGenerator
from uuid import uuid4

import sys
from pathlib import Path

# Add backend directory to sys.path to allow imports from src
sys.path.append(str(Path(__file__).parent.parent))

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool, StaticPool
from sqlalchemy import text

from src.api.deps import get_db
from src.config import settings
from src.core.rate_limit import limiter
from src.core.security import create_access_token, get_password_hash
from src.db.models import Base, Organization, User
from src.main import app
from src.services import member_geometry_refresh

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
# テストDBの単一利用（同時実行の直列化）
# ============================================================

# アドバイザリロックのキー。このリポジトリのテスト専用の任意の定数
_TEST_DB_LOCK_KEY = 20260801_0001
# 先行プロセスの待ち時間上限（秒）。全テスト実行が10分規模のため余裕を取る
_TEST_DB_LOCK_WAIT_SECONDS = 1800
# 待っている間、何秒ごとに「誰が握っているか」を出すか（2026-08-12 追加）
_TEST_DB_LOCK_REPORT_SECONDS = 15
# ロック接続に付ける名札。待つ側がこれを頼りに保持者を名指しする
_TEST_DB_LOCK_APP_PREFIX = "pytest-lock-"


def _lock_holder(cur) -> tuple[int, str, float] | None:
    """アドバイザリロックを握っている接続の (backend_pid, 名札, idle秒) を返す"""
    cur.execute(
        """
        SELECT a.pid, COALESCE(a.application_name, ''),
               EXTRACT(EPOCH FROM (now() - a.state_change))
        FROM pg_locks l
        JOIN pg_stat_activity a ON a.pid = l.pid
        WHERE l.locktype = 'advisory' AND l.granted
          AND ((l.classid::bigint << 32) | l.objid::bigint) = %s
        LIMIT 1
        """,
        (_TEST_DB_LOCK_KEY,),
    )
    row = cur.fetchone()
    return (row[0], row[1], float(row[2] or 0)) if row else None


def _holder_process_is_dead(app_name: str) -> bool:
    """ロック保持者の pytest プロセスが既に死んでいるか

    なぜ要るか（2026-08-12 実測で踏んだ事故）:
        pytest を中断（Ctrl-C / kill / タイムアウト）すると、ロックを握っていた
        psycopg2 接続が **PostgreSQL 側では idle のまま10分以上残る**。
        TCP の切断を DB がすぐには検知しないため。
        その間、次に起動した pytest は 1800 秒（30分）黙って待ち続け、
        `-q` では待機メッセージも出ないので **完全に無反応に見える**。
        実際にこの状態で「17%で止まる」「1件目で止まる」を何度も踏んだ。

    どう判定するか:
        ロック接続の application_name に自分の OS プロセスID を埋めておき、
        待つ側が同じマシン上でそのプロセスの生存を確認する。
        別ホスト・別コンテナから回している場合は判定できない（False を返す）
        ＝その場合は従来どおり待つ。誤って生きているプロセスを殺さない。
    """
    if not app_name.startswith(_TEST_DB_LOCK_APP_PREFIX):
        return False
    try:
        holder_pid = int(app_name[len(_TEST_DB_LOCK_APP_PREFIX):])
    except ValueError:
        return False
    try:
        os.kill(holder_pid, 0)   # 送信はしない。存在確認だけ
    except ProcessLookupError:
        return True
    except PermissionError:
        return False             # 別ユーザーのプロセス＝生きている
    return False


@pytest.fixture(scope="session", autouse=True)
def exclusive_test_database():
    """同じテストDBを2つの pytest プロセスが同時に使わないよう直列化する

    なぜ要るか:
        下の async_db_engine は関数ごとに create_all / drop_all する。別プロセスが
        同じ formwork_test_dev を触っていると、片方の drop_all が相手のテスト実行中に
        走り、UndefinedTableError / DuplicateTableError で散発的に落ちる。
        2026-08-01 実測: 単独実行は 6/6 緑、同じテストを2プロセス同時実行すると
        両方が error（UndefinedTableError 12件）になることを再現した。
        並列サブエージェントが同時に pytest を回す運用のため、実際に踏む。

    どう直すか:
        PostgreSQL のセッションアドバイザリロックで「同時に1プロセスだけ」を機械的に保証する。
        DB へ繋げない環境（DB 不要な単体テストだけを回す場合）では黙って素通りする
        ＝この仕組みが原因で新たに落ちることはない。

    ⚠ 2026-08-12 訂正: 旧コメントは「接続が切れると自動解放されるので、異常終了しても
      ロックは残らない」と書いていたが、**実測では残る**。
      pytest を中断すると psycopg2 の接続が PostgreSQL 側で idle のまま10分以上残り
      （TCP の切断を DB が即座に検知しない）、次の pytest が 1800 秒黙って待ち続ける。
      実際に「全スイートが17%で止まる」「1件目で止まる」を繰り返し踏んだ。
      対策として (1) ロック接続に自分の OS プロセスIDを名札として付ける
      (2) 待つ側は保持者を名指しして 15 秒ごとに報告する
      (3) 保持者のプロセスが既に死んでいれば待たずに解放する、を入れた。
    """
    import psycopg2

    dsn = TEST_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    try:
        conn = psycopg2.connect(dsn)
    except Exception as e:  # DB が無い環境では直列化を諦めて続行する
        print(f"DEBUG_FIXTURE: テストDBへ接続できないため直列化をスキップします: {e}",
              flush=True)
        yield
        return

    conn.autocommit = True
    deadline = time.monotonic() + _TEST_DB_LOCK_WAIT_SECONDS
    next_report = 0.0
    try:
        with conn.cursor() as cur:
            # 自分の名札を付ける。次に待つ側がこれで保持者を名指しできる
            cur.execute("SET application_name = %s",
                        (f"{_TEST_DB_LOCK_APP_PREFIX}{os.getpid()}",))
            while True:
                cur.execute("SELECT pg_try_advisory_lock(%s)", (_TEST_DB_LOCK_KEY,))
                if cur.fetchone()[0]:
                    break

                holder = _lock_holder(cur)

                # 中断された pytest の残骸なら、待たずに解放して進む。
                # 待っても永久に解放されない（DB は接続が死んだことを検知しない）
                if holder and _holder_process_is_dead(holder[1]):
                    print(
                        f"DEBUG_FIXTURE: テストDBのロックを、既に終了した pytest "
                        f"（{holder[1]} / DB接続 pid={holder[0]} / idle "
                        f"{holder[2]:.0f} 秒）が握ったままでした。解放して続行します。",
                        flush=True)
                    cur.execute("SELECT pg_terminate_backend(%s)", (holder[0],))
                    continue

                if time.monotonic() > deadline:
                    who = (f"（保持者: {holder[1] or '不明'} / DB接続 pid={holder[0]} / "
                           f"idle {holder[2]:.0f} 秒）") if holder else ""
                    raise TimeoutError(
                        f"テストDB {dsn.rsplit('/', 1)[-1]} を別の pytest プロセスが "
                        f"{_TEST_DB_LOCK_WAIT_SECONDS} 秒以上使い続けています{who}"
                    )

                # **待っていることを黙らない**。1回だけの出力だと、-q や
                # ログを tail している運用では「無反応」にしか見えない
                now = time.monotonic()
                if now >= next_report:
                    who = (f"保持者: {holder[1] or '不明'} / DB接続 pid={holder[0]} / "
                           f"idle {holder[2]:.0f} 秒") if holder else "保持者を特定できません"
                    print(f"DEBUG_FIXTURE: テストDBの解放待ち（{who}）", flush=True)
                    next_report = now + _TEST_DB_LOCK_REPORT_SECONDS
                time.sleep(1.0)
        yield
    finally:
        conn.close()  # ロックはセッション終了で解放される


# ============================================================
# Database Fixtures
# ============================================================

def _background_session_not_configured():
    raise AssertionError(
        "裏の形状更新のセッションが試験用に設定されていません。"
        "client フィクスチャを使うか member_geometry_refresh.configure() を呼んでください"
    )


@pytest.fixture(autouse=True)
def _background_refresh_uses_test_database():
    """裏の処理が settings.DATABASE_URL の DB（試験用ではない）へ接続しないようにする"""
    member_geometry_refresh.configure(
        session_factory=_background_session_not_configured, quiet_seconds=0,
    )
    yield
    member_geometry_refresh.configure()


@pytest_asyncio.fixture(scope="function")
async def async_db_engine(exclusive_test_database):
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
        # create_allは移行のトリガを作らない。認証のDB側の守りも公開と同じ物を使う。
        for filename, installer in (
            ('20261125_auth_generation', 'install_generation_trigger'),
            ('20261125_password_resets', 'install_reset_trigger'),
        ):
            migration_path = Path(__file__).parents[1] / f'alembic/versions/{filename}.py'
            spec = importlib.util.spec_from_file_location(filename, migration_path)
            migration = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(migration)
            await conn.run_sync(getattr(migration, installer))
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
    # 本番と同じく裏の処理は自前の接続で動かす（共有の async_db_session を渡さない）。
    # 別エンジンにする理由: 同じプールに接続が増えると、試験本体が直接呼ぶ計算パイプラインが
    # commit の後に別の接続へ移り、pg_temp の一時関数を見失う。NullPool なら commit ごとに
    # 接続が替わるので、裏の処理側の一時関数の作り忘れも検出できる。
    background_engine = create_async_engine(async_db_session.bind.url, poolclass=NullPool)
    member_geometry_refresh.configure(
        session_factory=async_sessionmaker(
            background_engine, class_=AsyncSession, expire_on_commit=False,
        ),
        quiet_seconds=0,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()
    await background_engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def real_client(async_db_engine) -> AsyncGenerator[AsyncClient, None]:
    """本物と同じ形の client（2026-11-15・反省の台帳 21）。

    要求ごとに新しいセッション（取引）を開き、要求の終わりで確定せずに閉じる（本物の get_db と同じ）。確定されない変更は
    要求の終わりで消えるので、commit の順の誤り（確定の後の書込）が試験で見える。`client` は試験のセッションを開いたまま
    API に渡すので、確定されない変更も試験から見えてしまう。
    使い方: 種のデータは呼ぶ前に commit する。結果は `read_back` で別の取引から読み直す。
    """
    factory = async_sessionmaker(async_db_engine, class_=AsyncSession, expire_on_commit=False)

    async def real_get_db():
        async with factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_db] = real_get_db
    background_engine = create_async_engine(async_db_engine.url, poolclass=NullPool)
    member_geometry_refresh.configure(
        session_factory=async_sessionmaker(background_engine, class_=AsyncSession, expire_on_commit=False),
        quiet_seconds=0,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await background_engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def read_back(async_session_factory):
    """別の取引で読み直す（要求が確定した物だけが見える）。`async with read_back() as db:` で使う。
    セッション工場は async_session_factory と同じ物（名前で読み直しの用途を示す・2026-11-15 レビュー）"""
    return async_session_factory


# ============================================================
# Test Data Fixtures
# ============================================================

@pytest.fixture
def allow_mock_ai_import(monkeypatch):
    """デモ用の解析（use_mock）を許可した環境として試す。既定では 403"""
    monkeypatch.setattr(settings, "ALLOW_MOCK_AI_IMPORT", True)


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
