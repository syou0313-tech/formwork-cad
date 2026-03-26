"""
ヘルスチェック API
"""
from fastapi import APIRouter
from sqlalchemy import text

from src.db.session import get_db_session

router = APIRouter()


@router.get("/health")
async def health_check():
    """
    ヘルスチェックエンドポイント
    DB接続を確認して状態を返す
    """
    try:
        async with get_db_session() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "healthy", "db": "connected"}
    except Exception as e:
        return {"status": "unhealthy", "db": "disconnected", "error": str(e)}
