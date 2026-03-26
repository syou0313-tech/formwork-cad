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
    """スナップショット作成リクエスト"""
    name: str
    description: str | None = None
    data: dict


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

    snapshot = Snapshot(
        project_id=project_id,
        name=snapshot_in.name,
        description=snapshot_in.description,
        data=snapshot_in.data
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

    try:
        # 既存のFloorを全削除（CascadeでMemberも削除）
        await db.execute(delete(Floor).where(Floor.project_id == project_id))
        await db.flush()

        # データの復元
        floors_data = data.get("floors", [])
        for f_data in floors_data:
            floor_id = UUID(f_data['id'])
            floor = Floor(
                id=floor_id,
                project_id=project_id,
                name=f_data['name'],
                elevation=f_data['elevation']
            )
            db.add(floor)

            members_data = f_data.get('members', [])
            for m_data in members_data:
                width = m_data.get('width', 0.5) or 0.5
                depth = m_data.get('depth', 0.5) or 0.5
                pos_x = m_data['pos_x']
                pos_z = m_data['pos_z']

                minx = pos_x - width / 2
                maxx = pos_x + width / 2
                miny = pos_z - depth / 2
                maxy = pos_z + depth / 2
                polygon = box(minx, miny, maxx, maxy)

                member = Member(
                    id=UUID(m_data['id']),
                    floor_id=floor_id,
                    type=m_data['type'],
                    name=m_data['name'],
                    width=m_data.get('width'),
                    height=m_data.get('height'),
                    depth=m_data.get('depth'),
                    pos_x=pos_x,
                    pos_y=m_data['pos_y'],
                    pos_z=pos_z,
                    geometry=WKTElement(polygon.wkt, srid=0),
                    is_confirmed=m_data.get('is_confirmed', False),
                    is_locked=m_data.get('is_locked', False),
                    is_deleted=m_data.get('is_deleted', False)
                )
                db.add(member)

        await db.commit()
        return {"message": "復元しました", "snapshot_id": str(snapshot.id)}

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
