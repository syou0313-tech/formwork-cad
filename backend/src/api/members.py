"""
部材 API (認証・IDOR対策済み)
"""
from typing import Literal, get_args
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from geoalchemy2 import WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel
from shapely.geometry import box
from sqlalchemy import or_, select, text
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Member, User
from src.services.formwork_classification_service import (
    DEFAULT_FORMWORK_TYPE,
    FormworkClassificationService,
)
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


def _resolved_location_type(member_type: str, requested: str | None) -> str:
    """新規部材の部位区分。未指定なら部材型から機械判定する（正典は1箇所）

    区分の判定規則を members.py に書き写すと、取込経路（import_pipeline_service）と
    手入力経路で「同じ FND なのに区分が違う」が起きる。判定は
    FormworkClassificationService だけが持ち、ここは呼ぶだけにする。
    """
    if requested is not None:
        return requested
    return FormworkClassificationService.location_type_for(member_type).value


def _resolved_formwork_type(requested: str | None) -> str:
    """新規部材の仕上げ区分。打放（EXPOSED）は判定根拠が未確定なので自動判定しない"""
    return requested if requested is not None else DEFAULT_FORMWORK_TYPE.value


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
    # 未指定(None)の扱いは経路で分かれる。
    #   新規作成 → FormworkClassificationService で部材型から機械判定する。
    #             固定既定 'ABOVE_GROUND' のままだと、手で足した FND が
    #             取込由来の FND と別区分になり、同じ基礎部材に別単価が当たる
    #             （location_type は内訳書の単価キー CORE:{formwork_type}:{location_type}）
    #   更新     → 保存済みの値を残す（指定漏れで人が決めた区分を消さない）
    formwork_type: FormworkTypeLiteral | None = None
    location_type: LocationTypeLiteral | None = None
    # 部材固有の属性（2026-08-01 段階1-2）。階段の step_count / riser / tread 等。
    # 未指定(None)は「変更しない」＝既存値を消さない。空にするなら明示的に {} を送る
    # （画面は部材全体を PUT で送り返すため、指定漏れで段数が消えると数量が黙って減る）
    properties: dict | None = None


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
    # 部材固有の属性（階段の段数・蹴上・踏面等）
    properties: dict | None = None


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
        properties=m.properties,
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
        formwork_type=_resolved_formwork_type(member_in.formwork_type),
        location_type=_resolved_location_type(member_in.type, member_in.location_type),
        properties=member_in.properties,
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
            formwork_type=_resolved_formwork_type(m_in.formwork_type),
            location_type=_resolved_location_type(m_in.type, m_in.location_type),
            properties=m_in.properties,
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
    # 未指定(None)は「今回は触っていない」＝保存済みの値を残す。
    # 人が区分を変えたら確定印を立てる。立てないと AI 再取込（replace）の
    # DELETE 条件（is_locked=false かつ is_confirmed=false）に引っかかって
    # 削除され、自動判定の既定値で作り直される＝人の判断が黙って消える。
    # 「値が変わったときだけ」に絞る（画面は部材全体を PUT で送り返すため、
    # 寸法だけ直した部材まで確定扱いにすると確定の意味が薄れる）
    _old_ft = str(getattr(member.formwork_type, "value", member.formwork_type) or "")
    _old_lt = str(getattr(member.location_type, "value", member.location_type) or "")
    _new_ft = member_in.formwork_type if member_in.formwork_type is not None else _old_ft
    _new_lt = member_in.location_type if member_in.location_type is not None else _old_lt
    member.formwork_type = _new_ft
    member.location_type = _new_lt
    if (_new_ft != _old_ft or _new_lt != _old_lt) and not member_in.is_confirmed:
        member.is_confirmed = True

    # 部材固有の属性（階段の段数・蹴上・踏面等）。
    # None は「今回は触っていない」＝保存済みの値を残す。金額に効く入力を
    # リクエストの指定漏れで黙って消さないため、消去は明示的な {} だけを受ける
    if member_in.properties is not None:
        member.properties = member_in.properties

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
    updates: dict  # is_confirmed, is_deleted, needs_review, formwork_type, etc.


# 一括更新で書き換えてよい列と、その値の検証規則。
# 型枠区分は単価が 1.3〜2 倍変わる金額直結の値なので、綴り違い（'FOUNDAION' 等）を
# DB エラー(500)に落とさず 422 で「何が正しいか」を返す
_BULK_BOOL_FIELDS = ("is_confirmed", "is_deleted", "is_locked", "needs_review")
_BULK_ENUM_FIELDS: dict[str, tuple[str, ...]] = {
    "formwork_type": get_args(FormworkTypeLiteral),
    "location_type": get_args(LocationTypeLiteral),
}
_BULK_ALLOWED_FIELDS = set(_BULK_BOOL_FIELDS) | set(_BULK_ENUM_FIELDS) | {"review_reason"}

# 人が値を決め直した列。ここが変わったら「人間が確定させた部材」として印を付ける。
# AI 再取込（replace）の DELETE 条件は is_locked / is_confirmed が両方 false の部材だけを
# 消すので、印が付かないと人が直した型枠区分が再取込で自動判定値へ黙って戻る
# （単価が 1.3〜2 倍変わる値なので、戻ったことに金額で気づく＝手遅れになる）
_HUMAN_DECISION_FIELDS = frozenset(_BULK_ENUM_FIELDS)


def _validate_bulk_updates(updates: dict) -> dict:
    """許可列だけを取り出し、値が列の型に合うことを確かめる"""
    safe: dict = {}
    for key, value in updates.items():
        if key not in _BULK_ALLOWED_FIELDS:
            continue  # 未知のキーは黙って捨てる（既存挙動）
        if key in _BULK_ENUM_FIELDS:
            allowed = _BULK_ENUM_FIELDS[key]
            if value not in allowed:
                raise HTTPException(
                    status_code=422,
                    detail=f"{key} に指定できるのは {', '.join(allowed)} のみです（受信値: {value}）",
                )
        elif key in _BULK_BOOL_FIELDS and not isinstance(value, bool):
            raise HTTPException(
                status_code=422, detail=f"{key} には true / false を指定してください（受信値: {value}）",
            )
        elif key == "review_reason" and value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail="review_reason には文字列を指定してください")
        safe[key] = value
    return safe


@router.patch("/floors/{floor_id}/members/bulk-update")
async def bulk_update_members(
    floor_id: UUID,
    body: BulkUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材を一括更新（レビュー承認・型枠区分の一括変更等）

    型枠区分（普通/打放・基礎部/地上部/設備基礎）はAIが決めない値なので、
    部材表で複数選択して人間がまとめて確定させる導線がここに要る。
    ロック中（人間確定値）の部材は対象外＝黙って書き換えない。

    型枠区分を変えた部材には is_confirmed=true を同時に立てる。
    立てないと AI 再取込（replace）の DELETE 条件
    （is_locked=false かつ is_confirmed=false）に引っかかって削除され、
    人が決めた区分が自動判定値で作り直される＝黙って元に戻る。
    呼び出し側が is_confirmed を明示している場合はその指定を尊重する。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="部材を更新する権限がありません",
        )

    await verify_floor_access(db, floor_id, org_id)

    safe_updates = _validate_bulk_updates(body.updates)
    if not safe_updates:
        raise HTTPException(status_code=422, detail="更新可能なフィールドがありません")
    if not body.member_ids:
        raise HTTPException(status_code=422, detail="対象の部材が指定されていません")

    # 人が決めた値を再取込から守る印。明示指定があるならそちらを優先する
    # （「確定を外す」という操作を潰さないため）
    if _HUMAN_DECISION_FIELDS & set(safe_updates) and "is_confirmed" not in safe_updates:
        safe_updates["is_confirmed"] = True

    # ORM の update を使う（Enum 列に文字列を渡しても型が解決される。
    # 生SQLの text() だと enum 列への代入で型キャストを自前で書く必要がある）
    result = await db.execute(
        sa_update(Member)
        .where(
            Member.floor_id == floor_id,
            Member.id.in_(body.member_ids),
            # ロック済みは人間確定値。一括操作で巻き込まない
            or_(Member.is_locked.is_(False), Member.is_locked.is_(None)),
        )
        .values(**safe_updates)
        .execution_options(synchronize_session=False)
    )
    await db.commit()

    # 実際に書き換わった件数を返す（指定件数を返すと、ロック済みで
    # 除外された分まで「更新しました」と嘘をつくことになる）
    updated = result.rowcount or 0
    skipped = len(body.member_ids) - updated
    message = f"{updated} 件の部材を更新しました"
    if skipped > 0:
        message += f"（{skipped} 件はロック中または対象外のため変更していません）"

    return {
        "message": message,
        "updated_count": updated,
        "skipped_count": skipped,
        "updated_fields": list(safe_updates.keys()),
    }
