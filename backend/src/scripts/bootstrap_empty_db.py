"""Bootstrap a fresh PostgreSQL+PostGIS DB so that Alembic can run from scratch.

Background
----------
formwork-cad の backend は FastAPI + async SQLAlchemy + PostGIS/SFCGAL 構成。
Docker 起動時に DB が空だと alembic upgrade head の初期マイグレーションが
PostGIS 拡張や空間インデックスに依存するため、順序を誤ると失敗する。

本スクリプトは:
1. alembic_version テーブルの有無で「空 DB」か判定
2. 空なら Postgres advisory lock を取得（backend/celery-worker の並行起動で
   二重 DDL を防ぐ）
3. ロック内で再チェック → PostGIS 拡張の有効化 →
   Base.metadata.create_all() でテーブル一括作成 → alembic stamp head
4. 非空なら即 skip

本スクリプトは冪等で、既に alembic_version を持つ DB には一切触れない。

鷹萬 (liquidform) プロジェクトで同じ構造を実装した経験を踏襲しつつ、
以下の違いに対応:
- async SQLAlchemy (create_async_engine / run_sync)
- PostgreSQL + PostGIS (拡張有効化を明示)
- DATABASE_URL は postgresql:// 形式で入ってくるため asyncpg に置換
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys

# WORKDIR=/app 前提。src/ 配下のモジュール解決のため /app を sys.path に追加
_APP_DIR = "/app"
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from src.config import settings  # noqa: E402
from src.db.models import Base  # noqa: E402, F401 (side-effect: register models)

logger = logging.getLogger("bootstrap_empty_db")
logging.basicConfig(
    level=logging.INFO,
    format="[bootstrap] %(message)s",
    stream=sys.stdout,
)

# Advisory lock key. 安定した 63bit 整数。
# ハッシュ由来: md5("formwork_cad_bootstrap_empty_db") の先頭 8 byte を整数化。
_LOCK_KEY = 4921380574619283715

# PostGIS/SFCGAL 拡張（マイグレーションで CREATE EXTENSION するが、
# 一部の初期マイグレーションが GEOMETRY 型を使うため bootstrap 段階で
# 事前に有効化しておく）
_REQUIRED_EXTENSIONS = ["postgis", "postgis_sfcgal"]


def _async_db_url() -> str:
    """設定から asyncpg ドライバ用の URL を組み立てる。"""
    url = settings.DATABASE_URL
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def _alembic_version_exists(engine) -> bool:
    """alembic_version テーブルが存在すれば True。行の有無は問わない。

    空の versions/ で運用している期間は alembic_version テーブル自体は存在するが
    行は 0。将来 autogenerate で initial migration を作った後は alembic stamp head
    で行が入る。どちらの段階でも「空DB からの bootstrap 不要」と判定すべきなので
    テーブル存在のみでチェックする。
    """
    async with engine.connect() as conn:
        try:
            result = await conn.execute(
                text(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema = current_schema() "
                    "AND table_name = 'alembic_version'"
                )
            )
            return result.first() is not None
        except Exception as e:  # noqa: BLE001
            logger.warning("alembic_version probe raised unexpected error: %r", e)
            return False


def _run_alembic_stamp_head() -> None:
    """alembic stamp head を subprocess で実行。非同期 engine との衝突回避のため。"""
    result = subprocess.run(
        ["alembic", "stamp", "head"],
        cwd=_APP_DIR,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.error(
            "alembic stamp head failed:\nstdout: %s\nstderr: %s",
            result.stdout,
            result.stderr,
        )
        raise RuntimeError("alembic stamp head failed")
    if result.stdout.strip():
        logger.info("alembic stamp stdout: %s", result.stdout.strip())
    logger.info("alembic stamp head done")


async def _bootstrap_under_lock(engine) -> None:
    """Advisory lock 下で安全に create_all + alembic_version 初期化を実行。"""
    async with engine.begin() as conn:
        # Advisory xact lock: トランザクション終了で自動解放
        await conn.execute(
            text("SELECT pg_advisory_xact_lock(:k)"),
            {"k": _LOCK_KEY},
        )

        # ロック待機中に別コンテナが bootstrap を完了した可能性があるので再チェック
        probe = await conn.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'alembic_version'"
            )
        )
        if probe.first() is not None:
            logger.info("alembic_version appeared while waiting for lock — skipping")
            return

        # PostGIS 拡張を有効化（既に有効なら no-op）
        for ext in _REQUIRED_EXTENSIONS:
            try:
                await conn.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))
                logger.info("extension ensured: %s", ext)
            except Exception as e:  # noqa: BLE001
                # SFCGAL は OS パッケージが無い環境でスキップ可能
                if "sfcgal" in ext:
                    logger.warning(
                        "extension %s failed (non-fatal, SFCGAL optional): %r",
                        ext, e,
                    )
                else:
                    raise

        logger.info("Creating all tables via Base.metadata.create_all")
        await conn.run_sync(Base.metadata.create_all)

        # alembic_version テーブルを明示的に作成する。
        # 空の versions/ ディレクトリ運用では alembic stamp head が no-op になり
        # alembic_version テーブル自体が作られない問題がある。
        # 将来 `alembic revision --autogenerate` で initial migration を作り直す
        # ことを前提に、今は空の alembic_version テーブルを手動で用意する。
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS alembic_version (
                version_num VARCHAR(32) NOT NULL,
                CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
            )
        """))
        logger.info("alembic_version table ensured (empty — autogenerate 後に stamp する)")

    # versions/ が空でなければ stamp head を実行（将来の再起動時用）
    versions_dir = os.path.join(_APP_DIR, "alembic", "versions")
    try:
        version_files = [
            f for f in os.listdir(versions_dir)
            if f.endswith(".py") and not f.startswith("__")
        ]
    except FileNotFoundError:
        version_files = []

    if version_files:
        logger.info("versions/ に %d 件のマイグレーションあり — stamp head 実行", len(version_files))
        _run_alembic_stamp_head()
    else:
        logger.info("versions/ は空 — stamp head をスキップ")


async def main() -> int:
    db_url = _async_db_url()
    # 接続ホスト部分だけ短く表示（パスワード漏洩防止）
    display_url = db_url.split("@")[-1] if "@" in db_url else "(hidden)"
    logger.info("connecting to DB host: %s", display_url)

    engine = create_async_engine(db_url, pool_pre_ping=True)
    try:
        if await _alembic_version_exists(engine):
            logger.info("alembic_version table present — no bootstrap needed")
            return 0

        logger.info("Fresh database detected — bootstrapping schema")
        try:
            await _bootstrap_under_lock(engine)
        except Exception as e:  # noqa: BLE001
            logger.exception("bootstrap failed: %s", e)
            return 1

        # 最終確認
        if not await _alembic_version_exists(engine):
            logger.error(
                "post-bootstrap verification failed: alembic_version still missing"
            )
            return 1

        logger.info("bootstrap complete")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
