"""
認証API
ログイン/ログアウト/トークン更新
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_db
from src.config import settings
from src.core.security import (
    create_access_token,
    create_refresh_token,
    verify_password,
    verify_token,
)
from src.db.models import RefreshToken, User

router = APIRouter()


# ============================================================
# Pydantic Schemas
# ============================================================

class LoginRequest(BaseModel):
    """ログインリクエスト"""
    email: str
    password: str


class LoginResponse(BaseModel):
    """ログインレスポンス"""
    status: str
    user: dict


class UserInfo(BaseModel):
    """ユーザー情報"""
    id: str
    email: str
    full_name: str | None
    role: str
    organization_id: str


# ============================================================
# Endpoints
# ============================================================


@router.post("/login", response_model=LoginResponse)
async def login_access_token(
    response: Response,
    login_data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """ログイン

    メール/パスワードで認証し、JWTをHttpOnly Cookieにセット
    """
    # ユーザー検索
    result = await db.execute(
        select(User).where(User.email == login_data.email)
    )
    user = result.scalar_one_or_none()

    # print(f"DEBUG: Login attempt for {login_data.email}")
    # print(f"DEBUG: User found: {user is not None}")
    if user:
        try:
            is_match = verify_password(login_data.password, user.hashed_password)
        except Exception:
            is_match = False
    else:
        is_match = False

    if not user or not is_match:
        # print("DEBUG: Login failed - Invalid credentials")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="メールアドレスまたはパスワードが正しくありません",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="アカウントが無効化されています",
        )

    # トークン生成
    access_token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
    )

    # リフレッシュトークンをDBに保存
    refresh_token_record = RefreshToken(
        user_id=user.id,
        token=refresh_token,
        expires_at=datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(refresh_token_record)

    # 最終ログイン日時を更新
    user.last_login_at = datetime.utcnow()
    await db.commit()

    # HttpOnly Cookieにセット
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=not settings.DEBUG,  # 本番のみSecure
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )

    return LoginResponse(
        status="success",
        user={
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "organization_id": str(user.organization_id),
        }
    )


@router.post("/logout")
async def logout(
    response: Response,
    current_user: User = Depends(get_current_user),
):
    """ログアウト

    Cookieを削除
    """
    response.delete_cookie("access_token")
    response.delete_cookie("refresh_token")

    return {"status": "success", "message": "ログアウトしました"}


@router.post("/refresh")
async def refresh_token(
    response: Response,
    db: AsyncSession = Depends(get_db),
    refresh_token: str | None = None,
):
    """トークン更新

    リフレッシュトークンから新しいアクセストークンを発行
    """
    # Cookieから取得を試みる
    # Note: 引数として受け取るか、リクエストから直接取得

    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="リフレッシュトークンがありません",
        )

    # トークン検証
    payload = verify_token(refresh_token, expected_type="refresh")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="無効なリフレッシュトークンです",
        )

    # DBでトークン確認
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token == refresh_token)
    )
    token_record = result.scalar_one_or_none()

    if not token_record or token_record.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="リフレッシュトークンが無効または期限切れです",
        )

    # ユーザー取得
    result = await db.execute(
        select(User).where(User.id == token_record.user_id)
    )
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="ユーザーが見つからないか無効化されています",
        )

    # 新しいアクセストークン生成
    new_access_token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
    )

    # Cookieにセット
    response.set_cookie(
        key="access_token",
        value=new_access_token,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

    return {"status": "success", "message": "トークンを更新しました"}


@router.get("/me", response_model=UserInfo)
async def get_me(
    current_user: User = Depends(get_current_user),
):
    """現在のユーザー情報を取得"""
    return UserInfo(
        id=str(current_user.id),
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
        organization_id=str(current_user.organization_id),
    )
