"""
組織管理 API
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_db, get_current_user, get_current_org_id
from src.core.permissions import Role, has_permission
from src.db.models import Organization, User

router = APIRouter()


class OrganizationUpdate(BaseModel):
    """組織更新リクエスト"""
    name: str


class OrganizationResponse(BaseModel):
    """組織レスポンス"""
    id: str
    name: str
    slug: str
    is_active: bool
    created_at: str


class UserResponse(BaseModel):
    """ユーザーレスポンス"""
    id: str
    email: str
    full_name: str | None
    role: str
    is_active: bool
    last_login_at: str | None
    created_at: str


@router.get("/current", response_model=OrganizationResponse)
async def get_current_organization(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """現在の組織情報を取得"""
    result = await db.execute(
        select(Organization).where(Organization.id == org_id)
    )
    org = result.scalar_one_or_none()

    if not org:
        raise HTTPException(status_code=404, detail="組織が見つかりません")

    return OrganizationResponse(
        id=str(org.id),
        name=org.name,
        slug=org.slug,
        is_active=bool(org.is_active),
        created_at=org.created_at.isoformat()
    )


@router.put("/current", response_model=OrganizationResponse)
async def update_current_organization(
    data: OrganizationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """組織情報を更新 (ownerのみ)"""
    # 権限チェック
    if not has_permission(current_user.role, Role.OWNER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="組織情報を更新する権限がありません"
        )

    result = await db.execute(
        select(Organization).where(Organization.id == org_id)
    )
    org = result.scalar_one_or_none()

    if not org:
        raise HTTPException(status_code=404, detail="組織が見つかりません")

    org.name = data.name
    await db.commit()
    await db.refresh(org)

    return OrganizationResponse(
        id=str(org.id),
        name=org.name,
        slug=org.slug,
        is_active=bool(org.is_active),
        created_at=org.created_at.isoformat()
    )


@router.get("/current/users", response_model=list[UserResponse])
async def list_organization_users(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """組織のユーザー一覧を取得"""
    result = await db.execute(
        select(User)
        .where(User.organization_id == org_id)
        .order_by(User.created_at.desc())
    )
    users = result.scalars().all()

    return [
        UserResponse(
            id=str(u.id),
            email=u.email,
            full_name=u.full_name,
            role=u.role,
            is_active=bool(u.is_active),
            last_login_at=u.last_login_at.isoformat() if u.last_login_at else None,
            created_at=u.created_at.isoformat()
        )
        for u in users
    ]


@router.delete("/current/users/{user_id}")
async def remove_organization_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """組織からユーザーを削除 (ownerのみ、自分は削除不可)"""
    # 権限チェック
    if not has_permission(current_user.role, Role.OWNER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ユーザーを削除する権限がありません"
        )

    # 自分自身は削除不可
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="自分自身を削除することはできません"
        )

    # IDOR対策
    result = await db.execute(
        select(User)
        .where(User.id == user_id)
        .where(User.organization_id == org_id)
    )
    target_user = result.scalar_one_or_none()

    if not target_user:
        raise HTTPException(status_code=404, detail="ユーザーが見つかりません")

    # オーナーは削除不可
    if target_user.role == "owner":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="オーナーを削除することはできません"
        )

    await db.delete(target_user)
    await db.commit()

    return {"message": "ユーザーを削除しました"}
