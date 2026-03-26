"""
テナントサービス
マルチテナント分離のための共通関数
IDOR対策を一元管理
"""
from uuid import UUID
from typing import TypeVar, Type

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.db.models import Organization, Project, Floor, Member, Snapshot, User

T = TypeVar("T")


class TenantService:
    """テナント分離サービス

    全てのデータアクセスは必ずこのサービスを経由し、
    organization_id によるフィルタリングを強制する。
    """

    # ============================================================
    # Organization
    # ============================================================

    @staticmethod
    async def get_organization(
        db: AsyncSession,
        org_id: UUID
    ) -> Organization:
        """組織を取得"""
        result = await db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        org = result.scalar_one_or_none()

        if not org:
            raise HTTPException(status_code=404, detail="組織が見つかりません")

        return org

    # ============================================================
    # Project
    # ============================================================

    @staticmethod
    async def get_project(
        db: AsyncSession,
        project_id: UUID,
        org_id: UUID
    ) -> Project:
        """プロジェクトを取得 (IDOR対策済み)"""
        result = await db.execute(
            select(Project)
            .where(Project.id == project_id)
            .where(Project.organization_id == org_id)
        )
        project = result.scalar_one_or_none()

        if not project:
            raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

        return project

    @staticmethod
    async def list_projects(
        db: AsyncSession,
        org_id: UUID
    ) -> list[Project]:
        """プロジェクト一覧を取得 (IDOR対策済み)"""
        result = await db.execute(
            select(Project)
            .where(Project.organization_id == org_id)
            .order_by(Project.created_at.desc())
        )
        return result.scalars().all()

    # ============================================================
    # Floor
    # ============================================================

    @staticmethod
    async def get_floor(
        db: AsyncSession,
        floor_id: UUID,
        org_id: UUID
    ) -> Floor:
        """階を取得 (IDOR対策済み: Floor→Project→Org連鎖)"""
        result = await db.execute(
            select(Floor)
            .options(selectinload(Floor.project))
            .where(Floor.id == floor_id)
        )
        floor = result.scalar_one_or_none()

        if not floor:
            raise HTTPException(status_code=404, detail="階が見つかりません")

        if floor.project.organization_id != org_id:
            raise HTTPException(status_code=404, detail="階が見つかりません")

        return floor

    # ============================================================
    # Member
    # ============================================================

    @staticmethod
    async def get_member(
        db: AsyncSession,
        member_id: UUID,
        org_id: UUID
    ) -> Member:
        """部材を取得 (IDOR対策済み: Member→Floor→Project→Org連鎖)"""
        result = await db.execute(
            select(Member)
            .options(selectinload(Member.floor).selectinload(Floor.project))
            .where(Member.id == member_id)
        )
        member = result.scalar_one_or_none()

        if not member:
            raise HTTPException(status_code=404, detail="部材が見つかりません")

        if member.floor.project.organization_id != org_id:
            raise HTTPException(status_code=404, detail="部材が見つかりません")

        return member

    @staticmethod
    async def list_members_by_floor(
        db: AsyncSession,
        floor_id: UUID,
        org_id: UUID
    ) -> list[Member]:
        """階の部材一覧を取得 (IDOR対策済み)"""
        # まず階へのアクセス権を確認
        await TenantService.get_floor(db, floor_id, org_id)

        result = await db.execute(
            select(Member).where(Member.floor_id == floor_id)
        )
        return result.scalars().all()

    # ============================================================
    # Snapshot
    # ============================================================

    @staticmethod
    async def get_snapshot(
        db: AsyncSession,
        snapshot_id: UUID,
        org_id: UUID
    ) -> Snapshot:
        """スナップショットを取得 (IDOR対策済み)"""
        result = await db.execute(
            select(Snapshot)
            .options(selectinload(Snapshot.project))
            .where(Snapshot.id == snapshot_id)
        )
        snapshot = result.scalar_one_or_none()

        if not snapshot:
            raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

        if snapshot.project.organization_id != org_id:
            raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

        return snapshot

    # ============================================================
    # User
    # ============================================================

    @staticmethod
    async def get_user(
        db: AsyncSession,
        user_id: UUID,
        org_id: UUID
    ) -> User:
        """ユーザーを取得 (IDOR対策済み)"""
        result = await db.execute(
            select(User)
            .where(User.id == user_id)
            .where(User.organization_id == org_id)
        )
        user = result.scalar_one_or_none()

        if not user:
            raise HTTPException(status_code=404, detail="ユーザーが見つかりません")

        return user

    @staticmethod
    async def list_users(
        db: AsyncSession,
        org_id: UUID
    ) -> list[User]:
        """組織のユーザー一覧を取得"""
        result = await db.execute(
            select(User)
            .where(User.organization_id == org_id)
            .order_by(User.created_at.desc())
        )
        return result.scalars().all()
