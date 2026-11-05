"""
ヘルスチェック API
"""
import asyncio
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from src.db.session import MAX_OVERFLOW, POOL_SIZE, engine, get_db_session

logger = logging.getLogger(__name__)

router = APIRouter()

# compose の healthcheck の timeout（3 秒）より短くする
HEALTH_DB_TIMEOUT_SECONDS = 2.5


async def _ping() -> None:
    async with get_db_session() as session:
        await session.execute(text("SELECT 1"))


@router.get("/health")
async def health_check():
    """
    ヘルスチェックエンドポイント
    DB接続を確認して状態を返す。異常時は 503 で、本文に例外文を入れない。
    """
    try:
        await asyncio.wait_for(_ping(), timeout=HEALTH_DB_TIMEOUT_SECONDS)
    except Exception:
        logger.exception("生存確認で DB に接続できませんでした")
        exhausted = engine.pool.checkedout() >= POOL_SIZE + MAX_OVERFLOW
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "db": "pool_exhausted" if exhausted else "disconnected",
            },
        )
    return {"status": "healthy", "db": "connected"}
