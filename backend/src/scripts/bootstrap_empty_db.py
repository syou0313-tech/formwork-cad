"""Bootstrap PostGIS extensions before alembic runs migrations.

Background
----------
formwork-cad の backend は FastAPI + async SQLAlchemy + PostGIS/SFCGAL 構成。
Alembic の initial migration が `geometry` 型を多用するため、
`alembic upgrade head` を実行する前に PostGIS 拡張が有効化されている
必要がある。

本スクリプトは entrypoint.sh から `alembic upgrade head` の前に呼ばれ、
以下のみを行う:
1. alembic_version テーブルがあれば即 skip (運用中の DB)
2. 無ければ Postgres advisory lock を取得 (backend と celery-worker の
   並行起動による race を回避)
3. ロック内で再チェック → PostGIS / postgis_sfcgal 拡張を有効化
4. 後段の `alembic upgrade head` がテーブルを作成する

M2 以前は bootstrap 自体が `Base.metadata.create_all` でテーブルを
作っていたが、正規 initial migration が用意されたため、テーブル作成は
alembic に一本化した。本スクリプトの責務は PostGIS 拡張の整備に限定。

冪等で、既に alembic_version を持つ DB には一切触れない。
"""
from __future__ import annotations

import asyncio
import logging
import sys

# WORKDIR=/app 前提。src/ 配下のモジュール解決のため /app を sys.path に追加
_APP_DIR = "/app"
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from src.config import settings  # noqa: E402

logger = logging.getLogger("bootstrap_empty_db")
logging.basicConfig(
    level=logging.INFO,
    format="[bootstrap] %(message)s",
    stream=sys.stdout,
)

# Advisory lock key. 安定した 63bit 整数。
# ハッシュ由来: md5("formwork_cad_bootstrap_empty_db") の先頭 8 byte を整数化。
_LOCK_KEY = 4921380574619283715

# alembic upgrade head の前に有効化が必要な拡張
_REQUIRED_EXTENSIONS = ["postgis", "postgis_sfcgal"]


def _async_db_url() -> str:
    """設定から asyncpg ドライバ用の URL を組み立てる。"""
    url = settings.DATABASE_URL
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def _alembic_version_exists(engine) -> bool:
    """alembic_version テーブルが存在すれば True (= 既に bootstrap 不要)。"""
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


async def _postgis_extension_present(engine) -> bool:
    """PostGIS 拡張が有効化されているか確認 (post-bootstrap verification 用)。"""
    async with engine.connect() as conn:
        try:
            result = await conn.execute(
                text("SELECT 1 FROM pg_extension WHERE extname = 'postgis'")
            )
            return result.first() is not None
        except Exception as e:  # noqa: BLE001
            logger.warning("postgis probe raised unexpected error: %r", e)
            return False


async def _bootstrap_under_lock(engine) -> None:
    """Advisory lock 下で PostGIS 拡張を有効化する。

    並行起動の race を解消し、alembic upgrade head が依存する拡張を整備する。
    テーブル作成自体は alembic に任せる (bootstrap の責務外)。
    """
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

    logger.info("PostGIS extensions ready — alembic upgrade head will create tables")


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

        logger.info("Fresh database detected — preparing PostGIS extensions")
        try:
            await _bootstrap_under_lock(engine)
        except Exception as e:  # noqa: BLE001
            logger.exception("bootstrap failed: %s", e)
            return 1

        # 後続の alembic upgrade head が走る前に PostGIS が有効である事を保証
        if not await _postgis_extension_present(engine):
            logger.error("post-bootstrap verification failed: postgis extension missing")
            return 1

        logger.info("bootstrap complete")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
