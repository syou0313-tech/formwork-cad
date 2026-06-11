"""
スナップショット API (認証・IDOR対策済み)
"""
from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from geoalchemy2 import WKTElement
from pydantic import BaseModel
from shapely.geometry import box
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_db, get_current_user, get_current_org_id
from src.core.permissions import Role, has_permission
from src.db.models import Project, Snapshot, Floor, Member, User

router = APIRouter()


class SnapshotCreate(BaseModel):
    """スナップショット作成リクエスト

    data を省略（または空 dict）した場合はサーバ側で現在のプロジェクト状態を
    完全シリアライズして保存する（推奨・通り芯/開口/型枠区分を含む完全版）。
    """
    name: str
    description: str | None = None
    data: dict | None = None


class SnapshotResponse(BaseModel):
    """スナップショットレスポンス"""
    id: UUID
    project_id: UUID
    name: str
    description: str | None
    created_at: datetime


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


async def verify_snapshot_access(
    db: AsyncSession,
    snapshot_id: UUID,
    org_id: UUID
) -> Snapshot:
    """スナップショットへのアクセス権限を検証 (IDOR対策)"""
    from sqlalchemy.orm import selectinload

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


@router.get("/projects/{project_id}/snapshots", response_model=list[SnapshotResponse])
async def list_snapshots(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """スナップショット一覧を取得"""
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    result = await db.execute(
        select(Snapshot)
        .where(Snapshot.project_id == project_id)
        .order_by(Snapshot.created_at.desc())
    )
    snapshots = result.scalars().all()
    return snapshots


@router.post("/projects/{project_id}/snapshots", response_model=SnapshotResponse)
async def create_snapshot(
    project_id: UUID,
    snapshot_in: SnapshotCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """スナップショットを作成"""
    # 権限チェック
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="スナップショットを作成する権限がありません"
        )

    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    # data 未指定ならサーバ側で完全スナップショットを構築する
    data = snapshot_in.data
    if not data:
        from src.services.snapshot_service import SnapshotService
        data = await SnapshotService.build_project_data(db, project_id)

    snapshot = Snapshot(
        project_id=project_id,
        name=snapshot_in.name,
        description=snapshot_in.description,
        data=data
    )

    db.add(snapshot)
    await db.commit()
    await db.refresh(snapshot)

    return snapshot


@router.post("/snapshots/{snapshot_id}/restore")
async def restore_snapshot(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """スナップショットから復元 (現在のデータを上書き)"""
    # 権限チェック
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="スナップショットを復元する権限がありません"
        )

    # IDOR対策
    snapshot = await verify_snapshot_access(db, snapshot_id, org_id)

    project_id = snapshot.project_id
    data = snapshot.data

    from src.services.snapshot_service import SnapshotService

    try:
        # 復元前の現在状態を安全スナップショットとして保存（復元の取り消しを可能にする）
        try:
            current_data = await SnapshotService.build_project_data(db, project_id)
            db.add(Snapshot(
                project_id=project_id,
                name="自動保存 (復元前)",
                description=f"スナップショット「{snapshot.name}」復元前の自動保存",
                data=current_data,
            ))
            await db.commit()
        except Exception as pre_err:
            await db.rollback()
            # 安全スナップショットの失敗は復元を止めない（ログのみ）
            import logging
            logging.getLogger(__name__).warning(f"復元前スナップショット失敗: {pre_err}")

        # 完全復元（通り芯・開口・型枠区分・確信度・needs_review を含む。
        # 旧実装の「Y境界に pos_z を使う軸バグ」も SnapshotService 側で解消済み）
        stats = await SnapshotService.restore_project_data(db, project_id, data)
        return {
            "message": "復元しました",
            "snapshot_id": str(snapshot.id),
            **stats,
        }

    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"復元エラー: {str(e)}")


@router.delete("/snapshots/{snapshot_id}")
async def delete_snapshot(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """スナップショットを削除"""
    # 権限チェック
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="スナップショットを削除する権限がありません"
        )

    # IDOR対策
    snapshot = await verify_snapshot_access(db, snapshot_id, org_id)

    await db.delete(snapshot)
    await db.commit()

    return {"message": "削除しました"}
