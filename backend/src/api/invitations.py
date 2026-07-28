"""
招待API
ユーザー招待の作成・検証・受諾
"""
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_db, get_current_user, get_current_org_id
from src.config import settings
from src.core.security import (
    generate_invitation_token,
    get_password_hash,
    create_access_token,
    create_refresh_token,
)
from src.core.permissions import Role, has_permission
from src.db.models import User, Invitation, Organization, RefreshToken

router = APIRouter()


# ============================================================
# Pydantic Schemas
# ============================================================

class InvitationCreate(BaseModel):
    """招待作成リクエスト"""
    email: EmailStr
    role: str = "member"


class InvitationResponse(BaseModel):
    """招待レスポンス（URLを含む）"""
    id: str
    email: str
    role: str
    invitation_link: str
    expires_at: datetime


class InvitationVerifyResponse(BaseModel):
    """招待検証レスポンス"""
    valid: bool
    email: str | None = None
    organization_name: str | None = None
    role: str | None = None


class InvitationAcceptRequest(BaseModel):
    """招待受諾リクエスト"""
    token: str
    password: str
    full_name: str


class InvitationAcceptResponse(BaseModel):
    """招待受諾レスポンス"""
    status: str
    user: dict




def _invite_base_url(request: Request) -> str:
    """招待URLの基点。ブラウザの Origin（ngrok 等の実公開URL）を優先する。

    旧実装は settings.INVITATION_BASE_URL（既定 localhost:3000）固定で、
    ngrok 経由で作った招待リンクが檀社長の端末から開けなかった（2026-07-28 是正）。
    """
    origin = request.headers.get("origin") or ""
    if origin.startswith("http://") or origin.startswith("https://"):
        return f"{origin}/invite"
    return settings.INVITATION_BASE_URL

# ============================================================
# Endpoints
# ============================================================

@router.post("", response_model=InvitationResponse)
async def create_invitation(
    request: Request,
    data: InvitationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """招待を作成

    管理者がユーザーを招待。招待URLをレスポンスで返す。
    """
    # 権限チェック (owner または admin のみ)
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="招待を作成する権限がありません",
        )

    # ロール検証
    try:
        role = Role(data.role)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"無効なロール: {data.role}",
        )

    # 既存ユーザーチェック
    existing_user = await db.execute(
        select(User).where(
            User.organization_id == org_id,
            User.email == data.email
        )
    )
    if existing_user.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このメールアドレスは既に登録されています",
        )

    # 既存の未使用招待をチェック
    existing_invitation = await db.execute(
        select(Invitation).where(
            Invitation.organization_id == org_id,
            Invitation.email == data.email,
            Invitation.used_at.is_(None),
            Invitation.expires_at > datetime.utcnow()
        )
    )
    if existing_invitation.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このメールアドレスには既に有効な招待があります",
        )

    # 招待トークン生成
    token = generate_invitation_token()
    expires_at = datetime.utcnow() + timedelta(hours=settings.INVITATION_EXPIRE_HOURS)

    # 招待作成
    invitation = Invitation(
        organization_id=org_id,
        email=data.email,
        role=data.role,
        token=token,
        invited_by=current_user.id,
        expires_at=expires_at,
    )
    db.add(invitation)
    await db.commit()
    await db.refresh(invitation)

    # 招待URLを生成
    invitation_link = f"{_invite_base_url(request)}/{token}"

    return InvitationResponse(
        id=str(invitation.id),
        email=invitation.email,
        role=invitation.role,
        invitation_link=invitation_link,
        expires_at=invitation.expires_at,
    )


@router.get("", response_model=list[InvitationResponse])
async def list_invitations(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """招待一覧を取得"""
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="招待一覧を表示する権限がありません",
        )

    result = await db.execute(
        select(Invitation).where(
            Invitation.organization_id == org_id,
            Invitation.used_at.is_(None)
        ).order_by(Invitation.created_at.desc())
    )
    invitations = result.scalars().all()

    return [
        InvitationResponse(
            id=str(inv.id),
            email=inv.email,
            role=inv.role,
            invitation_link=f"{_invite_base_url(request)}/{inv.token}",
            expires_at=inv.expires_at,
        )
        for inv in invitations
    ]


@router.delete("/{invitation_id}")
async def delete_invitation(
    invitation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """招待を取り消し"""
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="招待を取り消す権限がありません",
        )

    # IDOR対策: org_idでフィルタ
    result = await db.execute(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.organization_id == org_id
        )
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="招待が見つかりません",
        )

    await db.delete(invitation)
    await db.commit()

    return {"status": "success", "message": "招待を取り消しました"}


@router.get("/verify/{token}", response_model=InvitationVerifyResponse)
async def verify_invitation(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    """招待トークンを検証（認証不要）"""
    result = await db.execute(
        select(Invitation).where(Invitation.token == token)
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        return InvitationVerifyResponse(valid=False)

    if invitation.used_at:
        return InvitationVerifyResponse(valid=False)

    if invitation.expires_at < datetime.utcnow():
        return InvitationVerifyResponse(valid=False)

    # 組織名を取得
    org_result = await db.execute(
        select(Organization).where(Organization.id == invitation.organization_id)
    )
    organization = org_result.scalar_one_or_none()

    return InvitationVerifyResponse(
        valid=True,
        email=invitation.email,
        organization_name=organization.name if organization else None,
        role=invitation.role,
    )


@router.post("/accept", response_model=InvitationAcceptResponse)
async def accept_invitation(
    response: Response,
    data: InvitationAcceptRequest,
    db: AsyncSession = Depends(get_db),
):
    """招待を受諾してユーザー作成（認証不要）"""
    # 招待検証
    result = await db.execute(
        select(Invitation).where(Invitation.token == data.token)
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="招待が見つかりません",
        )

    if invitation.used_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="この招待は既に使用されています",
        )

    if invitation.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="招待の有効期限が切れています",
        )

    # パスワード検証
    if len(data.password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="パスワードは8文字以上である必要があります",
        )

    # ユーザー作成
    user = User(
        organization_id=invitation.organization_id,
        email=invitation.email,
        hashed_password=get_password_hash(data.password),
        full_name=data.full_name,
        role=invitation.role,
    )
    db.add(user)

    # 招待を使用済みに
    invitation.used_at = datetime.utcnow()

    await db.commit()
    await db.refresh(user)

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
    await db.commit()

    # Cookieにセット
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=not settings.DEBUG,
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

    return InvitationAcceptResponse(
        status="success",
        user={
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "organization_id": str(user.organization_id),
        }
    )
