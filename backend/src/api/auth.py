"""
認証API
ログイン/ログアウト/トークン更新
"""
from datetime import datetime, timedelta
import secrets
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_db
from src.api.auth_passwords import router as password_router
from src.config import settings
from src.core.rate_limit import (
    LOGIN_RATE_LIMIT,
    REFRESH_RATE_LIMIT,
    limiter,
    login_email_blocked,
    record_login_failure,
)
from src.core.security import (
    create_access_token,
    create_refresh_token,
    verify_password,
    verify_token,
    token_digest,
    token_matches_user,
)
from src.db.models import RefreshToken, User

router = APIRouter()
router.include_router(password_router)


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


def _cookie_secure(request: Request) -> bool:
    """Cookie の Secure 属性。https 経由（ngrok 等・X-Forwarded-Proto）なら必ず付与する。

    dev は localhost(http) と ngrok(https) を同一インスタンスで併用するため、
    DEBUG 固定でなくリクエストの実スキームで判定する（2026-07-28 フェーズ2-2）。
    """
    if request.headers.get("x-forwarded-proto", "").lower() == "https":
        return True
    if request.url.scheme == "https":
        return True
    return not settings.DEBUG



@router.post("/login", response_model=LoginResponse)
@limiter.limit(LOGIN_RATE_LIMIT)
async def login_access_token(
    request: Request,
    response: Response,
    login_data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """ログイン

    メール/パスワードで認証し、JWTをHttpOnly Cookieにセット
    （ブルートフォース対策: 10回/分/IP・2026-06-11 セキュリティ第2弾。
    メールアドレス単位の失敗回数も別に数える）
    """
    if login_email_blocked(login_data.email):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="ログインの失敗が続いたため、しばらく受け付けません。1分ほど待ってからお試しください",
        )

    # ユーザー検索
    #
    # `scalar_one_or_none()` を使わない理由（2026-08-03 段階5-1）:
    #     users.email に一意制約が無かった時期に作られたDBには、同じメールが
    #     2組織に入っている可能性がある。その状態でここが scalar_one_or_none だと
    #     MultipleResultsFound が素通りして 500 になり、**重複した双方が
    #     ログインできなくなる**（実測で再現済み）。
    #     いまは alembic (20260803_users_email_uq) が一意制約を張るので新規には
    #     起きないが、制約が入る前のDBやレプリカで踏み得るため、
    #     ここでも 500 ではなく「何が起きていて誰に言えばいいか」を返す。
    #     どちらのアカウントか機械には決められないので、推測でログインさせない。
    #
    # 大小無視で引く理由（2026-08-04 段階5-確定）:
    #     完全一致だと、DB に `Taro.Yamada@example.com` が入っている利用者は
    #     招待に書かれた表記でも全部小文字でも 401 になり、
    #     文言はパスワード誤りと同じなので**本人にも管理者にも原因が分からない**
    #     （実測で再現。DB内部の表記そのものを入れたときだけ 200 だった）。
    #     保存側は invitations.normalize_email で小文字に正規化するようにしたが、
    #     それ以前に作られた行を救うにはこちら側も大小無視で引く必要がある。
    #     重複しても 500 にしない下の分岐は残す（DBに大小違いが残っていても
    #     「どちらか」を機械が勝手に選ばない）。
    result = await db.execute(
        select(User).where(func.lower(User.email) == login_data.email.strip().lower())
        .with_for_update().execution_options(populate_existing=True)
    )
    matched_users = list(result.scalars().all())
    if len(matched_users) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="このメールアドレスのアカウントが複数登録されているため、"
                   "ログインできません。どちらのアカウントか判断できないため"
                   "処理を中止しました。システム管理者にご連絡ください"
                   "（users テーブルのメールアドレス重複の解消が必要です）。",
        )
    user = matched_users[0] if matched_users else None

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
        record_login_failure(login_data.email)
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
        token_version=user.token_version or 0,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )

    # 期限切れリフレッシュトークンの掃除（同一ユーザー分のみ・蓄積防止）
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.user_id == user.id,
            RefreshToken.expires_at < datetime.utcnow(),
        )
    )

    # リフレッシュトークンをDBに保存
    refresh_token_record = RefreshToken(
        user_id=user.id,
        token_hash=token_digest(refresh_token),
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
        secure=_cookie_secure(request),
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=_cookie_secure(request),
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
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """ログアウト

    利用者の世代を原子的に進め、全端末の通行証を失効させる。
    更新用Cookieが無い場合も失効する。更新処理と同じく利用者行を先にロックする。
    """
    await db.execute(update(User).where(User.id == current_user.id).values(
        token_version=func.coalesce(User.token_version, 0) + 1))
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == current_user.id))
    await db.commit()

    response.delete_cookie("access_token")
    response.delete_cookie("refresh_token")

    return {"status": "success", "message": "ログアウトしました"}


@router.post("/refresh")
@limiter.limit(REFRESH_RATE_LIMIT)
async def refresh_access_token(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    refresh_token: str | None = Cookie(default=None),
):
    """トークン更新

    HttpOnly Cookie のリフレッシュトークンから新しいアクセストークンを発行し、
    リフレッシュトークン自体もローテーションする（旧トークンは即時失効）。

    旧実装はクエリパラメータとして refresh_token を宣言しており
    Cookie を一切読まなかったため、Cookie 運用では常に 401＝構造的に死んでいた
    （2026-06-11 セキュリティ第2弾で修理）。
    """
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

    # 署名済みの利用者を先にロックし、logout/変更との順序をそろえる。
    result = await db.execute(
        select(User).where(User.id == UUID(payload.sub)).with_for_update()
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not token_matches_user(payload, user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="認証が無効になりました。もう一度ログインしてください",
        )

    digest = token_digest(refresh_token)
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == digest,
                                   RefreshToken.user_id == user.id).with_for_update()
        .execution_options(populate_existing=True)
    )
    token_record = result.scalar_one_or_none()
    matches = secrets.compare_digest(digest, token_record.token_hash if token_record else '0' * 64)
    if not token_record or not matches or token_record.expires_at <= datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="リフレッシュトークンが無効または期限切れです",
        )

    # 新しいトークン生成（リフレッシュトークンはローテーション）
    new_access_token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )
    new_refresh_token = create_refresh_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )

    # 旧トークンを失効させ、新トークンを保存（使い回し検知の最小実装）
    await db.execute(
        delete(RefreshToken).where(RefreshToken.id == token_record.id)
    )
    db.add(RefreshToken(
        user_id=user.id,
        token_hash=token_digest(new_refresh_token),
        expires_at=datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    ))
    await db.commit()

    # Cookieにセット
    response.set_cookie(
        key="access_token",
        value=new_access_token,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=new_refresh_token,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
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
