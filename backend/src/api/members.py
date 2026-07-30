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


# 全部材型（計算エンジン estimation_service の14部材型 + 特殊型枠7種と完全一致させる。
# ここに無い型は API の作成/更新/レスポンス検証で 422/500 になり「編集できない部材」が生まれる）
MemberType = Literal[
    # コア14部材型
    'COL', 'GIR', 'BEM', 'WAL', 'SLB', 'STR', 'FND', 'FGB', 'RWL', 'PAR', 'PIT',
    'DOM', 'EVE', 'HRW',
    # 特殊型枠7種（檀社長社内フォーマットの特殊型枠セクション）
    'MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC',
    # その他・開口
    'OTH', 'OPN',
]

# 型枠区分（檀社長社内フォーマット用・2026-05-12 追加）
FormworkTypeLiteral = Literal['NORMAL', 'EXPOSED']
LocationTypeLiteral = Literal['FOUNDATION', 'ABOVE_GROUND', 'EQUIPMENT_FOUNDATION']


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
    # 型枠区分（檀社長社内フォーマット用）
    formwork_type: FormworkTypeLiteral = 'NORMAL'
    location_type: LocationTypeLiteral = 'ABOVE_GROUND'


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
    effective_area: float | None = None
    geometry: str | None = None  # WKT
    rebar_size: str | None = None
    is_confirmed: bool
    is_locked: bool
    is_deleted: bool
    needs_review: bool = False
    review_reason: str | None = None
    # 型枠区分（檀社長社内フォーマット用）
    formwork_type: FormworkTypeLiteral = 'NORMAL'
    location_type: LocationTypeLiteral = 'ABOVE_GROUND'
    # 図面出所（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
    # 「この部材はどの図面の何頁のどこから読んだか」＋取込時のAI読取値。
    # 手入力・DXF取込は None＝辿れないことをそのまま返す
    source_drawing_id: UUID | None = None
    source_page: int | None = None
    source_bbox: list[float] | None = None
    ai_extracted: dict | None = None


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


def _member_to_response(m: Member) -> MemberResponse:
    """Member ORM オブジェクトから MemberResponse を構築"""
    return MemberResponse(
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
        is_anchor=m.is_anchor or False,
        relative_x=m.relative_x,
        relative_y=m.relative_y,
        pickup_order=m.pickup_order,
        confidence_score=m.confidence_score,
        formwork_area=m.formwork_area,
        formwork_area_sfcgal=m.formwork_area_sfcgal,
        effective_area=m.effective_area,
        geometry=get_wkt(m.geometry),
        rebar_size=m.rebar_size,
        is_confirmed=m.is_confirmed or False,
        is_locked=m.is_locked or False,
        is_deleted=m.is_deleted or False,
        needs_review=m.needs_review or False,
        review_reason=m.review_reason,
        formwork_type=(m.formwork_type.value if hasattr(m.formwork_type, 'value') else (m.formwork_type or 'NORMAL')),
        location_type=(m.location_type.value if hasattr(m.location_type, 'value') else (m.location_type or 'ABOVE_GROUND')),
        source_drawing_id=m.source_drawing_id,
        source_page=m.source_page,
        source_bbox=m.source_bbox,
        ai_extracted=m.ai_extracted,
    )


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
        "members": [_member_to_response(m) for m in members],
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
        is_deleted=member_in.is_deleted,
        formwork_type=member_in.formwork_type,
        location_type=member_in.location_type,
    )

    db.add(member)
    await db.commit()
    await db.refresh(member)

    background_tasks.add_task(SpatialCalculationServiceV2.recalculate_member_cluster, db, member.id)

    return _member_to_response(member)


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
            is_deleted=m_in.is_deleted,
            formwork_type=m_in.formwork_type,
            location_type=m_in.location_type,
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

    return [_member_to_response(m) for m in new_members_db]


@router.get("/members/{member_id}", response_model=MemberResponse)
async def get_member(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材詳細を取得"""
    member = await verify_member_access(db, member_id, org_id)

    return _member_to_response(member)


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
        # ロック解除（is_locked: true→false）だけは許可する。
        # 旧実装は解除リクエストも 403 で拒否する「片道ロック」になっており、
        # 誤ロック時に管理者の全部材一括解除しか戻す手段が無かった。
        if member_in.is_locked is False:
            member.is_locked = False
            await db.commit()
            await db.refresh(member)
            return _member_to_response(member)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています（解除するにはロックを外してください）"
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

    # 型枠区分（檀社長社内フォーマット用）
    member.formwork_type = member_in.formwork_type
    member.location_type = member_in.location_type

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

    return _member_to_response(member)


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


# ============================================================
# 一括更新
# ============================================================

class BulkUpdateRequest(BaseModel):
    """一括更新リクエスト"""
    member_ids: list[UUID]
    updates: dict  # is_confirmed, is_deleted, needs_review, etc.


@router.patch("/floors/{floor_id}/members/bulk-update")
async def bulk_update_members(
    floor_id: UUID,
    body: BulkUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材を一括更新（レビュー承認・削除等）"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を更新する権限がありません",
        )

    await verify_floor_access(db, floor_id, org_id)

    # 許可されたフィールドのみ
    allowed_fields = {
        "is_confirmed", "is_deleted", "is_locked", "needs_review", "review_reason",
        "formwork_type", "location_type",  # 型枠区分（檀社長社内フォーマット用）
    }
    safe_updates = {k: v for k, v in body.updates.items() if k in allowed_fields}

    if not safe_updates:
        raise HTTPException(status_code=422, detail="更新可能なフィールドがありません")

    # SET句を動的に構築
    set_clauses = ", ".join([f"{k} = :{k}" for k in safe_updates])
    params = {**safe_updates, "floor_id": floor_id, "ids": [str(mid) for mid in body.member_ids]}

    await db.execute(
        text(f"""
            UPDATE members
            SET {set_clauses}
            WHERE floor_id = :floor_id
              AND id = ANY(:ids::uuid[])
              AND COALESCE(is_locked, false) = false
        """),
        params,
    )
    await db.commit()

    return {"message": f"{len(body.member_ids)} 件の部材を更新しました", "updated_fields": list(safe_updates.keys())}
