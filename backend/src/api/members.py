"""
部材 API (認証・IDOR対策済み)
"""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from geoalchemy2 import WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel
from shapely.geometry import box
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Member, User
from src.services.master_data_service import MasterDataService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

router = APIRouter()


MemberType = Literal[
    'COL', 'GIR', 'BEM', 'WAL', 'SLB', 'STR', 'FND', 'FGB', 'RWL', 'PAR', 'PIT', 'OTH', 'OPN', 'DOM'
]


class MemberCreate(BaseModel):
    """部材作成リクエスト"""
    type: MemberType
    name: str
    width: float | None = None
    height: float | None = None
    depth: float | None = None
    # Parametric Inputs
    grid_id_x: UUID | None = None
    grid_id_y: UUID | None = None
    offset_x: float = 0.0
    offset_y: float = 0.0
    offset_z: float = 0.0
    # Absolute Inputs (Fallback/Result)
    pos_x: float = 0
    pos_y: float = 0
    pos_z: float = 0
    geometry: str | None = None # WKT Polygon (Optional)
    is_confirmed: bool = False
    is_locked: bool = False
    is_deleted: bool = False


class MemberResponse(BaseModel):
    """部材レスポンス"""
    id: UUID
    type: MemberType
    name: str
    width: float | None = None
    height: float | None = None
    depth: float | None = None
    
    # Parametric Info
    grid_id_x: UUID | None = None
    grid_id_y: UUID | None = None
    offset_x: float = 0.0
    offset_y: float = 0.0
    offset_z: float = 0.0

    # Absolute Coordinates (Calculated by DB if parametric)
    pos_x: float
    pos_y: float
    pos_z: float

    # Anchor System
    is_anchor: bool = False
    relative_x: float | None = None
    relative_y: float | None = None
    pickup_order: int | None = None
    confidence_score: float | None = None

    formwork_area: float | None = None
    formwork_area_sfcgal: float | None = None
    geometry: str | None = None  # WKT
    rebar_size: str | None = None
    is_confirmed: bool
    is_locked: bool
    is_deleted: bool


# ============================================================
# ヘルパー関数: IDOR対策用
# ============================================================

async def verify_floor_access(
    db: AsyncSession,
    floor_id: UUID,
    org_id: UUID
) -> Floor:
    """階へのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Floor)
        .options(selectinload(Floor.project))
        .where(Floor.id == floor_id)
    )
    floor = result.scalar_one_or_none()

    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")

    if floor.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Floor not found")

    return floor


async def verify_member_access(
    db: AsyncSession,
    member_id: UUID,
    org_id: UUID
) -> Member:
    """部材へのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Member)
        .options(selectinload(Member.floor).selectinload(Floor.project))
        .where(Member.id == member_id)
    )
    member = result.scalar_one_or_none()

    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    if member.floor.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Member not found")

    return member


def get_wkt(geometry):
    if geometry is None:
        return None
    try:
        return to_shape(geometry).wkt
    except Exception:
        return str(geometry)


# ============================================================
# エンドポイント
# ============================================================

@router.get("/floors/{floor_id}/members", response_model=dict)
async def list_members(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """階の部材一覧を取得"""
    await verify_floor_access(db, floor_id, org_id)

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    members = result.scalars().all()

    return {
        "members": [
            MemberResponse(
                id=m.id,
                type=m.type,
                name=m.name,
                width=m.width,
                height=m.height,
                depth=m.depth,
                grid_id_x=m.grid_id_x,
                grid_id_y=m.grid_id_y,
                offset_x=m.offset_x,
                offset_y=m.offset_y,
                offset_z=m.offset_z,
                pos_x=m.pos_x,
                pos_y=m.pos_y,
                pos_z=m.pos_z,
                formwork_area_sfcgal=m.formwork_area_sfcgal,
                geometry=get_wkt(m.geometry),
                is_confirmed=m.is_confirmed,
                is_locked=m.is_locked,
                is_deleted=m.is_deleted
            ) for m in members
        ],
        "total": len(members)
    }


@router.post("/floors/{floor_id}/members", response_model=MemberResponse)
async def create_member(
    floor_id: UUID,
    member_in: MemberCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材を追加"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を追加する権限がありません"
        )

    await verify_floor_access(db, floor_id, org_id)

    width, depth, height = MasterDataService.resolve_dimensions(
        member_in.name, member_in.type, member_in.width, member_in.depth, member_in.height
    )

    from src.services.orientation_service import OrientationService

    temp_member = Member(
        floor_id=floor_id,
        type=member_in.type,
        name=member_in.name,
        width=width,
        height=height,
        depth=depth,
        pos_x=member_in.pos_x,
        pos_y=member_in.pos_y,
        pos_z=member_in.pos_z
    )

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    existing_members = result.scalars().all()

    OrientationService.fix_orientations([temp_member], list(existing_members))

    width = temp_member.width
    height = temp_member.height
    depth = temp_member.depth

    if not member_in.grid_id_x and not member_in.grid_id_y:
        minx = member_in.pos_x - (width or 0) / 2
        maxx = member_in.pos_x + (width or 0) / 2
        miny = member_in.pos_y - (depth or 0) / 2
        maxy = member_in.pos_y + (depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        geometry_element = WKTElement(polygon.wkt, srid=0)
    else:
        geometry_element = None

    member = Member(
        floor_id=floor_id,
        type=member_in.type,
        name=member_in.name,
        width=width,
        height=height,
        depth=depth,
        grid_id_x=member_in.grid_id_x,
        grid_id_y=member_in.grid_id_y,
        offset_x=member_in.offset_x,
        offset_y=member_in.offset_y,
        offset_z=member_in.offset_z,
        pos_x=member_in.pos_x,
        pos_y=member_in.pos_y,
        pos_z=member_in.pos_z,
        geometry=geometry_element,
        is_confirmed=member_in.is_confirmed,
        is_locked=member_in.is_locked,
        is_deleted=member_in.is_deleted
    )

    db.add(member)
    await db.commit()
    await db.refresh(member)

    background_tasks.add_task(SpatialCalculationServiceV2.recalculate_member_cluster, db, member.id)

    return MemberResponse(
        id=member.id,
        type=member.type,
        name=member.name,
        width=member.width,
        height=member.height,
        depth=member.depth,
        grid_id_x=member.grid_id_x,
        grid_id_y=member.grid_id_y,
        offset_x=member.offset_x,
        offset_y=member.offset_y,
        offset_z=member.offset_z,
        pos_x=member.pos_x,
        pos_y=member.pos_y,
        pos_z=member.pos_z,
        formwork_area=member.formwork_area,
        formwork_area_sfcgal=member.formwork_area_sfcgal,
        geometry=get_wkt(member.geometry),
        is_confirmed=member.is_confirmed,
        is_locked=member.is_locked,
        is_deleted=member.is_deleted
    )


@router.post("/floors/{floor_id}/members/bulk", response_model=list[MemberResponse])
async def bulk_create_members(
    floor_id: UUID,
    members_in: list[MemberCreate],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材を一括追加 (AI解析結果用)"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を追加する権限がありません"
        )

    await verify_floor_access(db, floor_id, org_id)

    from src.services.orientation_service import OrientationService

    result = await db.execute(select(Member).where(Member.floor_id == floor_id))
    existing_members = result.scalars().all()

    new_members_db = []
    for m_in in members_in:
        width, depth, height = MasterDataService.resolve_dimensions(
            m_in.name, m_in.type, m_in.width, m_in.depth, m_in.height
        )

        new_member = Member(
            floor_id=floor_id,
            type=m_in.type,
            name=m_in.name,
            width=width,
            height=height,
            depth=depth,
            pos_x=m_in.pos_x,
            pos_y=m_in.pos_y,
            pos_z=m_in.pos_z,
            is_confirmed=m_in.is_confirmed,
            is_locked=m_in.is_locked,
            is_deleted=m_in.is_deleted
        )
        new_members_db.append(new_member)

    OrientationService.fix_orientations(new_members_db, list(existing_members))

    for m in new_members_db:
        minx = m.pos_x - (m.width or 0) / 2
        maxx = m.pos_x + (m.width or 0) / 2
        miny = m.pos_y - (m.depth or 0) / 2
        maxy = m.pos_y + (m.depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        m.geometry = WKTElement(polygon.wkt, srid=0)

    db.add_all(new_members_db)
    await db.commit()

    stmt = select(Floor).where(Floor.id == floor_id)
    result_list = (await db.execute(stmt)).scalar_one_or_none()
    if result_list:
        background_tasks.add_task(
            SpatialCalculationServiceV2.run_full_pipeline,
            db, result_list.project_id
        )

    return [
        MemberResponse(
            id=m.id,
            type=m.type,
            name=m.name,
            width=m.width,
            height=m.height,
            depth=m.depth,
            # No parametric info for bulk yet
            pos_x=m.pos_x,
            pos_y=m.pos_y,
            pos_z=m.pos_z,
            formwork_area=m.formwork_area,
            formwork_area_sfcgal=m.formwork_area_sfcgal,
            is_confirmed=m.is_confirmed,
            is_locked=m.is_locked,
            is_deleted=m.is_deleted
        ) for m in new_members_db
    ]


@router.get("/members/{member_id}", response_model=MemberResponse)
async def get_member(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材詳細を取得"""
    member = await verify_member_access(db, member_id, org_id)

    return MemberResponse(
        id=member.id,
        type=member.type,
        name=member.name,
        width=member.width,
        height=member.height,
        depth=member.depth,
        grid_id_x=member.grid_id_x,
        grid_id_y=member.grid_id_y,
        offset_x=member.offset_x,
        offset_y=member.offset_y,
        offset_z=member.offset_z,
        pos_x=member.pos_x,
        pos_y=member.pos_y,
        pos_z=member.pos_z,
        formwork_area=member.formwork_area,
        formwork_area_sfcgal=member.formwork_area_sfcgal,
        is_confirmed=member.is_confirmed,
        is_locked=member.is_locked,
        is_deleted=member.is_deleted
    )


@router.put("/members/{member_id}", response_model=MemberResponse)
async def update_member(
    member_id: UUID,
    member_in: MemberCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材を更新"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を編集する権限がありません"
        )

    member = await verify_member_access(db, member_id, org_id)

    if member.is_locked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています"
        )

    member.type = member_in.type
    member.name = member_in.name
    
    member.grid_id_x = member_in.grid_id_x
    member.grid_id_y = member_in.grid_id_y
    member.offset_x = member_in.offset_x
    member.offset_y = member_in.offset_y
    member.offset_z = member_in.offset_z

    member.pos_x = member_in.pos_x
    member.pos_y = member_in.pos_y
    member.pos_z = member_in.pos_z
    
    member.is_confirmed = member_in.is_confirmed
    member.is_locked = member_in.is_locked

    width, depth, height = MasterDataService.resolve_dimensions(
        member_in.name, member_in.type, member_in.width, member_in.depth, member_in.height
    )
    member.width = width
    member.depth = depth
    member.height = height

    # --- Parametric Deformation Logic (Auto-Connectivity) ---
    old_min_x = member.pos_x - (member.width or 0) / 2
    old_max_x = member.pos_x + (member.width or 0) / 2
    old_min_y = member.pos_y - (member.depth or 0) / 2
    old_max_y = member.pos_y + (member.depth or 0) / 2

    # Update Geometry
    if not member_in.grid_id_x and not member_in.grid_id_y and not member_in.geometry:
        minx = member.pos_x - (width or 0) / 2
        maxx = member.pos_x + (width or 0) / 2
        miny = member.pos_y - (depth or 0) / 2
        maxy = member.pos_y + (depth or 0) / 2
        polygon = box(minx, miny, maxx, maxy)
        member.geometry = WKTElement(polygon.wkt, srid=0)
    elif member_in.geometry:
        member.geometry = WKTElement(member_in.geometry, srid=0)
    
    # Check for deformation
    new_min_x = member.pos_x - (member.width or 0) / 2
    new_max_x = member.pos_x + (member.width or 0) / 2
    new_min_y = member.pos_y - (member.depth or 0) / 2
    new_max_y = member.pos_y + (member.depth or 0) / 2

    dx_left = new_min_x - old_min_x
    dx_right = new_max_x - old_max_x
    dy_top = new_min_y - old_min_y 
    dy_bottom = new_max_y - old_max_y

    has_deformation = abs(dx_left) > 1e-4 or abs(dx_right) > 1e-4 or abs(dy_top) > 1e-4 or abs(dy_bottom) > 1e-4

    await db.commit()
    await db.refresh(member)

    if has_deformation and not member_in.geometry:
        eps = 0.05
        # RIGHT
        if abs(dx_right) > 1e-4:
            query = text("""
                UPDATE members
                SET 
                    width = (pos_x + width/2) - :new_bound,
                    pos_x = (:new_bound + (pos_x + width/2)) / 2,
                    geometry = ST_MakeEnvelope(:new_bound, pos_y - depth/2, pos_x + width/2, pos_y + depth/2, 0)
                WHERE 
                    id != :me 
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_x - width/2) - :old_bound) < :eps
            """)
            await db.execute(query, {"new_bound": new_max_x, "old_bound": old_max_x, "me": member.id, "floor": member.floor_id, "eps": eps})

        # LEFT
        if abs(dx_left) > 1e-4:
            query = text("""
                UPDATE members
                SET 
                    width = :new_bound - (pos_x - width/2),
                    pos_x = ((pos_x - width/2) + :new_bound) / 2,
                    geometry = ST_MakeEnvelope(pos_x - width/2, pos_y - depth/2, :new_bound, pos_y + depth/2, 0)
                WHERE 
                    id != :me 
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_x + width/2) - :old_bound) < :eps
            """)
            await db.execute(query, {"new_bound": new_min_x, "old_bound": old_min_x, "me": member.id, "floor": member.floor_id, "eps": eps})

        # BOTTOM
        if abs(dy_bottom) > 1e-4:
             query = text("""
                UPDATE members
                SET 
                    depth = (pos_y + depth/2) - :new_bound,
                    pos_y = (:new_bound + (pos_y + depth/2)) / 2,
                    geometry = ST_MakeEnvelope(pos_x - width/2, :new_bound, pos_x + width/2, pos_y + depth/2, 0)
                WHERE 
                    id != :me 
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_y - depth/2) - :old_bound) < :eps
            """)
             await db.execute(query, {"new_bound": new_max_y, "old_bound": old_max_y, "me": member.id, "floor": member.floor_id, "eps": eps})

        # TOP
        if abs(dy_top) > 1e-4:
             query = text("""
                UPDATE members
                SET 
                    depth = :new_bound - (pos_y - depth/2),
                    pos_y = ((pos_y - depth/2) + :new_bound) / 2,
                    geometry = ST_MakeEnvelope(pos_x - width/2, pos_y - depth/2, pos_x + width/2, :new_bound, 0)
                WHERE 
                    id != :me 
                    AND floor_id = :floor
                    AND (type = 'GIR' OR type = 'BEM')
                    AND abs((pos_y + depth/2) - :old_bound) < :eps
            """)
             await db.execute(query, {"new_bound": new_min_y, "old_bound": old_min_y, "me": member.id, "floor": member.floor_id, "eps": eps})

        await db.commit()

    background_tasks.add_task(SpatialCalculationServiceV2.recalculate_member_cluster, db, member_id)

    return MemberResponse(
        id=member.id,
        type=member.type,
        name=member.name,
        width=member.width,
        height=member.height,
        depth=member.depth,
        grid_id_x=member.grid_id_x,
        grid_id_y=member.grid_id_y,
        offset_x=member.offset_x,
        offset_y=member.offset_y,
        offset_z=member.offset_z,
        pos_x=member.pos_x,
        pos_y=member.pos_y,
        pos_z=member.pos_z,
        formwork_area=member.formwork_area,
        formwork_area_sfcgal=member.formwork_area_sfcgal,
        is_confirmed=member.is_confirmed,
        is_locked=member.is_locked,
        is_deleted=member.is_deleted
    )


@router.delete("/members/{member_id}")
async def delete_member(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材を削除"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を削除する権限がありません"
        )

    member = await verify_member_access(db, member_id, org_id)

    if member.is_locked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています"
        )

    await db.delete(member)
    await db.commit()

    return {"message": "削除しました"}
