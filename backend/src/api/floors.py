"""階（Floor）API — 追加・複製・更新・削除

2026-07-28 フェーズ1-1 で新設。従来はプロジェクト作成時の 1F 固定生成のみで
階を増やす手段が存在せず、RC9階の実案件（UACJ）を入力できなかった。
"""
import logging
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Grid, Member, Opening, Project, User

logger = logging.getLogger(__name__)

router = APIRouter()


class FloorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    elevation: float = Field(ge=-100.0, le=500.0, description="階の基準高さ（m）")


class FloorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    elevation: float | None = Field(default=None, ge=-100.0, le=500.0)


class FloorDuplicate(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    elevation: float = Field(ge=-100.0, le=500.0)


async def _verify_project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """IDOR対策: 自組織のプロジェクトのみ"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


async def _verify_floor(db: AsyncSession, floor_id: UUID, org_id: UUID) -> Floor:
    """IDOR対策: 階→プロジェクト→組織の連鎖で自組織のみ"""
    result = await db.execute(
        select(Floor)
        .join(Project, Project.id == Floor.project_id)
        .where(Floor.id == floor_id)
        .where(Project.organization_id == org_id)
    )
    floor = result.scalar_one_or_none()
    if not floor:
        raise HTTPException(status_code=404, detail="階が見つかりません")
    return floor


def _require_member(current_user: User) -> None:
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="階を編集する権限がありません",
        )


def _floor_response(floor: Floor, member_count: int = 0) -> dict:
    return {
        "id": floor.id,
        "project_id": floor.project_id,
        "name": floor.name,
        "elevation": floor.elevation,
        "member_count": member_count,
    }


@router.post("/projects/{project_id}/floors")
async def create_floor(
    project_id: UUID,
    body: FloorCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """階を追加する"""
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)

    # 同名階の重複は混乱の元なので拒否（「2F」が2つ等）
    dup = await db.execute(
        select(func.count()).select_from(Floor)
        .where(Floor.project_id == project_id, Floor.name == body.name)
    )
    if dup.scalar_one() > 0:
        raise HTTPException(status_code=400, detail=f"階「{body.name}」は既に存在します")

    floor = Floor(id=uuid4(), project_id=project_id,
                  name=body.name, elevation=body.elevation)
    db.add(floor)
    await db.commit()
    return _floor_response(floor)


@router.patch("/floors/{floor_id}")
async def update_floor(
    floor_id: UUID,
    body: FloorUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """階の名称・高さを変更する。

    **pos_z は書き換えない**（2026-08-02 段階2でZ基準を確定）。
    pos_z は「その階の床を0とした階内相対Z」で、世界座標は pos_z + floors.elevation。
    階の高さを変えれば所属部材は自動的に一緒に動くため、pos_z を差分で足す必要はない。
    旧実装は pos_z を絶対Zとみなして差分を足し込んでおり、階内相対で入る取込データと
    食い違って「高さを直すたびに部材が階内でずれる」状態だった。
    規約の正典: backend/src/db/queries/spatial_queries.py 冒頭
    """
    _require_member(current_user)
    floor = await _verify_floor(db, floor_id, org_id)

    if body.name is not None and body.name != floor.name:
        dup = await db.execute(
            select(func.count()).select_from(Floor)
            .where(Floor.project_id == floor.project_id, Floor.name == body.name,
                   Floor.id != floor_id)
        )
        if dup.scalar_one() > 0:
            raise HTTPException(status_code=400, detail=f"階「{body.name}」は既に存在します")
        floor.name = body.name

    if body.elevation is not None and body.elevation != floor.elevation:
        # 部材の pos_z は触らない（階内相対のため階ごと動く）。
        # 3D形状（solid_geometry）は次の積算実行で pos_z + 新 elevation から作り直される
        # （geometry_hash の材料に elevation を含めてあるのでキャッシュで素通りしない）
        floor.elevation = body.elevation

    await db.commit()
    return _floor_response(floor)


@router.post("/floors/{floor_id}/duplicate")
async def duplicate_floor(
    floor_id: UUID,
    body: FloorDuplicate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """基準階を複製して新しい階を作る（RC造の同一平面階の展開用）。

    - 部材・開口・通り芯を新IDで複製する。**pos_z はそのまま複製する**
      （階内相対Zなので、複製先の階でも床からの高さは同じ。世界座標は
       複製先の floors.elevation を足して決まる・2026-08-02 段階2でZ基準を確定）
    - ロック（人間確定）と確認済みフラグは新しい階では未確定に戻す
      （別の階の物理的実体であり、人間の確定はその階で改めて行うため）
    - 計算値（formwork_area 等）はコピーし、次回積算実行で再計算される
    """
    _require_member(current_user)
    src_floor = await _verify_floor(db, floor_id, org_id)

    dup = await db.execute(
        select(func.count()).select_from(Floor)
        .where(Floor.project_id == src_floor.project_id, Floor.name == body.name)
    )
    if dup.scalar_one() > 0:
        raise HTTPException(status_code=400, detail=f"階「{body.name}」は既に存在します")

    new_floor = Floor(id=uuid4(), project_id=src_floor.project_id,
                      name=body.name, elevation=body.elevation)
    db.add(new_floor)

    # 通り芯の複製
    grids = (await db.execute(
        select(Grid).where(Grid.floor_id == floor_id)
    )).scalars().all()
    for g in grids:
        db.add(Grid(id=uuid4(), floor_id=new_floor.id, axis_type=g.axis_type,
                    label=g.label, coordinate=g.coordinate))

    # 部材の複製（開口含む・親子リンクは複製後に張り直す）
    members = (await db.execute(
        select(Member)
        .options(selectinload(Member.openings))
        .where(Member.floor_id == floor_id,
               func.coalesce(Member.is_deleted, False) == False)  # noqa: E712
    )).scalars().all()

    id_map: dict[UUID, UUID] = {}
    new_members: dict[UUID, Member] = {}
    member_count = 0
    for m in members:
        new_id = uuid4()
        id_map[m.id] = new_id
        nm = Member(
            id=new_id,
            floor_id=new_floor.id,
            type=m.type, name=m.name,
            width=m.width, height=m.height, depth=m.depth,
            pos_x=m.pos_x, pos_y=m.pos_y,
            # 階内相対Zなのでそのまま複製する（高さ差分は足さない）
            pos_z=m.pos_z,
            offset_x=m.offset_x, offset_y=m.offset_y, offset_z=m.offset_z,
            relative_x=m.relative_x, relative_y=m.relative_y,
            is_anchor=m.is_anchor, pickup_order=m.pickup_order,
            geometry=m.geometry,
            is_locked=False, is_confirmed=False,
            is_deleted=False, is_snapped=m.is_snapped,
            confidence_score=m.confidence_score,
            integrity_status=m.integrity_status,
            integrity_message=m.integrity_message,
            rebar_size=m.rebar_size,
            formwork_type=m.formwork_type, location_type=m.location_type,
            formwork_area=m.formwork_area,
            formwork_area_sfcgal=m.formwork_area_sfcgal,
            concrete_volume=m.concrete_volume,
            effective_area=m.effective_area,
            needs_review=m.needs_review, review_reason=m.review_reason,
            offset_from_parent_x=m.offset_from_parent_x,
            offset_from_parent_y=m.offset_from_parent_y,
            offset_from_parent_z=m.offset_from_parent_z,
        )
        db.add(nm)
        new_members[new_id] = nm
        member_count += 1
        for o in (m.openings or []):
            db.add(Opening(
                id=uuid4(), member_id=new_id,
                type=o.type, name=o.name,
                width=o.width, height=o.height,
                offset_x=o.offset_x, offset_z=o.offset_z,
                area=o.area,
            ))

    # 親子リンクの張り直し（複製セット内のみ・外部参照は安全に切る）
    await db.flush()
    for m in members:
        if m.parent_member_id and m.parent_member_id in id_map:
            new_members[id_map[m.id]].parent_member_id = id_map[m.parent_member_id]

    await db.commit()
    logger.info(f"階複製: {src_floor.name} → {body.name}（部材{member_count}件）")
    return _floor_response(new_floor, member_count)


@router.delete("/floors/{floor_id}")
async def delete_floor(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """階を削除する（所属部材・通り芯ごと）。最後の1階は削除不可。

    削除順は FK 依存（NO ACTION）に合わせ 親子解除→members→grids→floor
    （snapshot_service.restore_project_data と同じ規約・2026-07-28 実測）
    """
    _require_member(current_user)
    floor = await _verify_floor(db, floor_id, org_id)

    count = await db.execute(
        select(func.count()).select_from(Floor)
        .where(Floor.project_id == floor.project_id)
    )
    if count.scalar_one() <= 1:
        raise HTTPException(status_code=400, detail="最後の階は削除できません")

    # ロック部材（人間確定値）がある階の削除は保護（先にロック解除が必要）
    locked = await db.execute(
        select(func.count()).select_from(Member)
        .where(Member.floor_id == floor_id,
               func.coalesce(Member.is_locked, False) == True)  # noqa: E712
    )
    locked_count = locked.scalar_one()
    if locked_count > 0:
        raise HTTPException(
            status_code=409,
            detail=f"確定済み（ロック中）の部材が{locked_count}件あります。ロックを解除してから削除してください",
        )

    await db.execute(
        update(Member).where(Member.floor_id == floor_id).values(parent_member_id=None)
    )
    await db.execute(delete(Member).where(Member.floor_id == floor_id))
    await db.execute(delete(Grid).where(Grid.floor_id == floor_id))
    await db.execute(delete(Floor).where(Floor.id == floor_id))
    await db.commit()
    return {"message": f"階「{floor.name}」を削除しました"}
