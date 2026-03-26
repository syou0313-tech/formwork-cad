"""
API 依存関係
認証・マルチテナント対応版
"""
from typing import AsyncGenerator
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import verify_token
from src.db.models import User
from src.db.session import async_session_maker


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """DBセッションを取得"""
    # Debug Logging
    import logging
    debug_logger = logging.getLogger("db_debug")
    if not debug_logger.handlers:
        handler = logging.FileHandler("db_debug.log")
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        handler.setFormatter(formatter)
        debug_logger.addHandler(handler)
        debug_logger.setLevel(logging.INFO)

    debug_logger.info("DEBUG: get_db called")

    async with async_session_maker() as session:
        try:
            yield session
        finally:
            await session.close()


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    access_token: str | None = Cookie(default=None)
) -> User:
    """現在の認証済みユーザーを取得

    HttpOnly Cookieからトークンを取得し、検証後ユーザーを返す
    """
    import sys
    # print(f"DEBUG PRINT: Cookies: ...", file=sys.stderr, flush=True)

    # Debug Cookie Logging
    import logging
    debug_logger = logging.getLogger("auth_debug")
    if not debug_logger.handlers:
        handler = logging.FileHandler("auth_debug.log")
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        handler.setFormatter(formatter)
        debug_logger.addHandler(handler)
        debug_logger.setLevel(logging.INFO)

    debug_logger.info(f"DEBUG: get_current_user called for path: {request.url.path}")
    debug_logger.info(f"DEBUG: Cookies received: {request.cookies.keys()}")
    if access_token:
        debug_logger.info("DEBUG: access_token found in Cookie")
    else:
        debug_logger.info("DEBUG: access_token MISSING from Cookie")

    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="認証が必要です",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # トークン検証
    payload = verify_token(access_token, expected_type="access")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="無効なトークンです",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # ユーザー取得
    user_id = UUID(payload.sub)
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="ユーザーが見つかりません",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="アカウントが無効化されています",
        )

    return user


async def get_current_user_optional(
    request: Request,
    db: AsyncSession = Depends(get_db),
    access_token: str | None = Cookie(default=None)
) -> User | None:
    """現在のユーザーを取得（オプション）

    認証が必須でない場合に使用
    """
    if not access_token:
        return None

    payload = verify_token(access_token, expected_type="access")
    if not payload:
        return None

    user_id = UUID(payload.sub)
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user and user.is_active:
        return user

    return None


def get_current_org_id(current_user: User = Depends(get_current_user)) -> UUID:
    """現在のユーザーの組織IDを取得

    IDOR対策: 全クエリでこのIDを使用してフィルタリング
    """
    return current_user.organization_id
