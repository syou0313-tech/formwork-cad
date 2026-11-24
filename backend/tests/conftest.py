"""
テスト設定・フィクスチャ
"""
import os
import time
import json
import platform
from contextlib import contextmanager
from importlib.metadata import version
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
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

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


# 既定は従来方式。採用は同一入力での比較結果を見て幹が決める。
def _test_reset_mode():
    mode = os.environ.get("FW_TEST_DB_RESET_MODE", "recreate")
    if mode not in {"recreate", "truncate"}:
        raise ValueError("FW_TEST_DB_RESET_MODE must be recreate or truncate")
    return mode


_SCHEMA_RESET_MODULES = frozenset({
    "test_invitations.py", "test_active_calculation_task_migration.py",
    "test_calculation_reasons_member_index.py", "test_human_input_review.py",
    "test_explicit_shape_confirmation.py", "test_input_evidence_integration.py",
})


def _needs_recreate(node):
    return node.path.name in _SCHEMA_RESET_MODULES or node.get_closest_marker("db_schema") is not None


_EVIDENCE = {}


def pytest_configure(config):
    config.addinivalue_line("markers", "db_schema: model table definitions change; recreate for this test")
    _test_reset_mode()  # タイプミスを旧方式への黙った復帰にしない。
    _EVIDENCE.clear()
    _EVIDENCE.update(collected=[], reports=[], collection_errors=[], db_metrics=[],
                     db_modes={}, schema_events=[], started=time.monotonic())


def pytest_collection_finish(session):
    _EVIDENCE["collected"] = [item.nodeid for item in session.items]


def pytest_collectreport(report):
    if report.failed:
        _EVIDENCE["collection_errors"].append(report.nodeid)


def pytest_runtest_logreport(report):
    row = dict(nodeid=report.nodeid, when=report.when, outcome=report.outcome, duration=report.duration)
    if hasattr(report, "wasxfail"):
        row["wasxfail"] = str(report.wasxfail)
    if report.skipped and not hasattr(report, "wasxfail"):
        row["skip_reason"] = str(report.longrepr[2]) if isinstance(report.longrepr, tuple) else str(report.longrepr)
    _EVIDENCE["reports"].append(row)


def pytest_sessionfinish(session, exitstatus):
    destination = os.environ.get("FW_TEST_DB_EVIDENCE")
    if destination:
        payload = {key: value for key, value in _EVIDENCE.items() if key != "started"}
        payload.update(exit_code=int(exitstatus), seconds=time.monotonic() - _EVIDENCE["started"],
                       reset_mode=_test_reset_mode(), versions={"python": platform.python_version(),
                       **{name.replace('-', '_'): version(name) for name in
                          ("pytest", "pytest-asyncio", "sqlalchemy", "asyncpg")}})
        path = Path(destination)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(path)


@contextmanager
def _db_timing(nodeid, operation):
    start = time.monotonic()
    try:
        yield
    finally:
        _EVIDENCE["db_metrics"].append(dict(nodeid=nodeid, operation=operation,
                                           seconds=time.monotonic() - start))


# 物理ID、統計、行数、採番の現在値、一時スキーマを含めない。
# 拡張の所有物は除外。関数は drop_all では消えないので独立した項目として記録する。
_RESET_SCHEMA_SQL = text("""
WITH relations AS (
    SELECT c.*, n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
      AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass
                      AND d.objid=c.oid AND d.deptype='e')
), types AS (
    SELECT t.*, n.nspname FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
      AND t.typrelid=0 AND t.typelem=0
      AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_type'::regclass
                      AND d.objid=t.oid AND d.deptype='e')
), parts AS (
    SELECT 'schemas' kind, jsonb_build_array(nspname) value FROM pg_namespace
        WHERE nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema'
    UNION ALL
    SELECT 'relations', jsonb_build_array(nspname,relname,relkind,relpersistence,
        reloptions,relrowsecurity,relforcerowsecurity,relreplident,
        CASE WHEN relkind IN ('v','m') THEN pg_get_viewdef(oid) ELSE NULL END,
        pg_get_expr(relpartbound,oid)) value FROM relations
    UNION ALL
    SELECT 'columns', jsonb_build_array(c.nspname,c.relname,a.attnum,a.attname,
        format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,
        a.attisdropped,a.attcollation::regcollation::text,pg_get_expr(d.adbin,d.adrelid))
        FROM relations c JOIN pg_attribute a ON a.attrelid=c.oid
        LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        WHERE c.relkind IN ('r','p','v','m','f','c') AND a.attnum>0
    UNION ALL
    SELECT 'constraints', jsonb_build_array(n.nspname,c.conname,c.conrelid::regclass::text,
        c.contypid::regtype::text,pg_get_constraintdef(c.oid),c.convalidated,c.condeferrable,c.condeferred)
        FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace
        WHERE c.conrelid IN (SELECT oid FROM relations) OR c.contypid IN (SELECT oid FROM types)
    UNION ALL
    SELECT 'indexes', jsonb_build_array(c.nspname,c.relname,pg_get_indexdef(i.indexrelid),
        i.indisvalid,i.indisready,i.indisunique,i.indisprimary,i.indisreplident)
        FROM relations c JOIN pg_index i ON i.indexrelid=c.oid
    UNION ALL
    SELECT 'triggers', jsonb_build_array(c.nspname,c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid))
        FROM relations c JOIN pg_trigger t ON t.tgrelid=c.oid WHERE NOT t.tgisinternal
    UNION ALL
    SELECT 'sequences', jsonb_build_array(c.nspname,c.relname,s.seqtypid::regtype::text,
        s.seqstart,s.seqincrement,s.seqmax,s.seqmin,s.seqcache,s.seqcycle,
        d.refobjid::regclass::text,d.refobjsubid,d.deptype)
        FROM relations c JOIN pg_sequence s ON s.seqrelid=c.oid
        LEFT JOIN pg_depend d ON d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype IN ('a','i')
    UNION ALL
    SELECT 'types', jsonb_build_array(t.nspname,t.typname,t.typtype,t.typnotnull,t.typdefault,
        t.typbasetype::regtype::text,t.typtypmod,
        (SELECT jsonb_agg(e.enumlabel ORDER BY e.enumsortorder) FROM pg_enum e WHERE e.enumtypid=t.oid))
        FROM types t
    UNION ALL
    SELECT 'functions', jsonb_build_array(n.nspname,p.proname,pg_get_function_identity_arguments(p.oid),
        pg_get_functiondef(p.oid)) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema' AND p.prokind IN ('f','p')
          AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=p.oid AND d.deptype='e')
)
SELECT kind, jsonb_agg(value ORDER BY value) FROM parts GROUP BY kind ORDER BY kind
""")


async def _schema_snapshot(connection):
    return dict((await connection.execute(_RESET_SCHEMA_SQL)).all())


def _schema_difference(before, after):
    return {key: {"before": before.get(key, []), "after": after.get(key, [])}
            for key in before.keys() | after.keys() if before.get(key, []) != after.get(key, [])}


async def _assert_reset_connection(connection):
    expected = make_url(TEST_DATABASE_URL).database
    if not expected or not (expected == "formwork_test" or expected.startswith("formwork_test_")):
        raise RuntimeError("DB reset requires a formwork_test database")
    actual = (await connection.execute(text("SELECT current_database()"))).scalar_one()
    if actual != expected:
        raise RuntimeError("DB reset connected to an unexpected database")
    # 消去を待たせたり、後から書き戻したりする接続を黙って終了させない。
    sessions = (await connection.execute(text("""
        SELECT pid, state FROM pg_stat_activity WHERE datname=current_database()
          AND pid <> pg_backend_pid() AND application_name <> :lock_name
          AND backend_type='client backend'
    """), {"lock_name": f"{_TEST_DB_LOCK_APP_PREFIX}{os.getpid()}"})).all()
    if sessions:
        raise RuntimeError(f"DB reset found {len(sessions)} unclosed connections")
    await connection.execute(text("SET LOCAL lock_timeout='5s'"))


async def _truncate_models(connection):
    preparer = connection.dialect.identifier_preparer
    tables = ", ".join(preparer.format_table(table) for table in Base.metadata.sorted_tables)
    await connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY RESTRICT"))


@pytest.fixture(scope="session")
def _db_reset_state(exclusive_test_database):
    state = {"ready": False, "extensions": False, "snapshot": None, "poisoned": False}
    yield state
    if state["ready"] and not state["poisoned"]:
        # 関数ごとの非同期イベントループを持ち越さず、最後の表も片付ける。
        engine = create_engine(TEST_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://"), poolclass=NullPool)
        try:
            with _db_timing("<session>", "drop_all"), engine.begin() as connection:
                Base.metadata.drop_all(connection)
        finally:
            engine.dispose()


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
    lock_wait_started = time.monotonic()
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
                    _EVIDENCE["db_metrics"].append(dict(nodeid="<session>", operation="db_lock_wait",
                                                       seconds=time.monotonic() - lock_wait_started))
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
async def async_db_engine(exclusive_test_database, _db_reset_state, request):
    """エンジンとループは関数単位。表の再利用だけを明示設定で選べる。"""
    mode = _test_reset_mode()
    state = _db_reset_state
    nodeid = request.node.nodeid
    recreate = mode == "recreate" or _needs_recreate(request.node)
    _EVIDENCE["db_modes"][nodeid] = "recreate" if recreate else "truncate"
    if state["poisoned"]:
        raise RuntimeError("DB reset failed in an earlier test")
    async_url = TEST_DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    with _db_timing(nodeid, "engine_create"):
        engine = create_async_engine(async_url, echo=False)
    if mode == "recreate":
        try:
            async with engine.begin() as connection:
                with _db_timing(nodeid, "extensions"):
                    await connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
                    await connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
                with _db_timing(nodeid, "create_all"):
                    await connection.run_sync(Base.metadata.create_all)
            try:
                yield engine
            finally:
                with _db_timing(nodeid, "drop_all"):
                    async with engine.begin() as connection:
                        await connection.run_sync(Base.metadata.drop_all)
        finally:
            with _db_timing(nodeid, "engine_dispose"):
                await engine.dispose()
        return

    # この接続は試験へ渡さない。失敗した取引・SET・一時表を引き継がない。
    cleanup_engine = create_async_engine(async_url, poolclass=NullPool)
    try:
        async with cleanup_engine.begin() as connection:
            with _db_timing(nodeid, "schema_check"):
                await _assert_reset_connection(connection)
                if state["ready"]:
                    difference = _schema_difference(state["snapshot"], await _schema_snapshot(connection))
                    if difference:
                        _EVIDENCE["schema_events"].append(dict(nodeid=nodeid, unexpected=True, difference=difference))
                        raise RuntimeError("DB schema changed between tests")
            if recreate and state["ready"]:
                with _db_timing(nodeid, "drop_all"):
                    await connection.run_sync(Base.metadata.drop_all)
                state["ready"] = False
            if not state["extensions"]:
                with _db_timing(nodeid, "extensions"):
                    await connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
                    await connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
                state["extensions"] = True
            if not state["ready"]:
                with _db_timing(nodeid, "schema_check"):
                    before = await _schema_snapshot(connection)
                    leftover = [row[:2] for row in before.get("relations", []) if row[2] in {"r", "p", "f", "v", "m"}]
                    if leftover:
                        raise RuntimeError(f"DB reset found unexpected tables: {leftover}")
                with _db_timing(nodeid, "create_all"):
                    await connection.run_sync(Base.metadata.create_all)
                with _db_timing(nodeid, "schema_check"):
                    state["snapshot"] = await _schema_snapshot(connection)
                state["ready"] = True
        try:
            yield engine
        finally:
            # 依存するfixtureの後始末が済み、プールも閉じてから消去する。
            with _db_timing(nodeid, "engine_dispose"):
                await engine.dispose()
            async with cleanup_engine.begin() as connection:
                with _db_timing(nodeid, "schema_check"):
                    await _assert_reset_connection(connection)
                    difference = _schema_difference(state["snapshot"], await _schema_snapshot(connection))
                    if difference:
                        _EVIDENCE["schema_events"].append(dict(nodeid=nodeid, unexpected=not recreate,
                                                              difference=difference))
                    if difference and not recreate:
                        raise RuntimeError(f"Undeclared DB schema change in {nodeid}: {sorted(difference)}")
                if recreate:
                    with _db_timing(nodeid, "drop_all"):
                        await connection.run_sync(Base.metadata.drop_all)
                    state["ready"] = False
                    state["snapshot"] = None
                else:
                    with _db_timing(nodeid, "truncate"):
                        await _truncate_models(connection)
    except Exception:
        state["poisoned"] = True
        request.session.shouldstop = "DB reset failed; refusing to continue with an uncertain database"
        raise
    finally:
        # setup途中の例外でも接続を残さない。
        await engine.dispose()
        await cleanup_engine.dispose()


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
