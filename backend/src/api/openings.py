"""
開口部 CRUD API (認証・IDOR対策済み)
"""
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from geoalchemy2.shape import to_shape
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Member, Opening, User
from src.services.calculation_constants import OPENING_AWARE_TYPES
from src.services.opening_service import OpeningProcessingService

router = APIRouter()


# ============================================================
# Schemas
# ============================================================

class OpeningCreate(BaseModel):
    """開口部作成リクエスト"""
    type: str  # "WINDOW", "DOOR", "OTHER"
    name: str | None = None
    width: float
    height: float
    offset_x: float = 0.0
    offset_z: float = 0.0


class OpeningResponse(BaseModel):
    """開口部レスポンス"""
    id: UUID
    member_id: UUID
    type: str
    name: str | None = None
    width: float
    height: float
    offset_x: float
    offset_z: float
    area: float | None = None
    is_deducted: bool = False
    edge_area: float | None = None
    geometry_2d: str | None = None
    # 数量に反映されない部材型に登録された場合の警告（2026-08-01 段階1-4）。
    # 登録自体は拒否しない（図面上は実在する開口なので記録は残す）が、
    # 「保存された＝数量に効いた」と誤解させないため画面へ返す
    warning: str | None = None


# ============================================================
# ヘルパー関数: IDOR対策用
# ============================================================

async def verify_member_access(
    db: AsyncSession,
    member_id: UUID,
    org_id: UUID,
) -> Member:
    """部材へのアクセス権限を検証 (IDOR対策)"""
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


async def verify_opening_access(
    db: AsyncSession,
    opening_id: UUID,
    org_id: UUID,
) -> Opening:
    """開口部へのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Opening)
        .options(
            selectinload(Opening.member)
            .selectinload(Member.floor)
            .selectinload(Floor.project)
        )
        .where(Opening.id == opening_id)
    )
    opening = result.scalar_one_or_none()
    if not opening:
        raise HTTPException(status_code=404, detail="開口部が見つかりません")
    if opening.member.floor.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="開口部が見つかりません")
    return opening


def _get_geometry_2d_wkt(opening: Opening) -> str | None:
    """geometry_2d を WKT 文字列に変換"""
    if opening.geometry_2d is None:
        return None
    try:
        return to_shape(opening.geometry_2d).wkt
    except Exception:
        return None


# 旧表記 → 現行表記の対応。SLA は「スラブの旧表記」（calculation_constants.PRIORITY_MAP）で、
# 幾何B（spatial_queries）や HYBRID_B_TYPES は SLB と同一に扱うのに、
# 開口の控除だけは SLB しか見ていない（積算A の分岐でも SLA は _calc_generic 行き）。
# ここで SLA を黙って SLB 扱いに広げると、誰も指示していないのに数量（＝金額）が動く。
# 動かさずに「種別を SLB に直せば控除される」という出口だけを人へ見せる。
LEGACY_TYPE_ALIASES: dict[str, str] = {"SLA": "SLB"}


def unsupported_type_warning(member_type: str | None) -> str | None:
    """開口が数量に反映されない部材型なら警告文、反映される型なら None

    「登録できたのに数量が1円も動かない」を人が気づけるようにするための文言。
    判定の正典は calculation_constants.OPENING_AWARE_TYPES（積算A・幾何Bと共有）。
    """
    if member_type in OPENING_AWARE_TYPES:
        return None
    alias = LEGACY_TYPE_ALIASES.get(member_type or "")
    if alias:
        return (
            f"この部材の種別は {member_type}（{alias} の旧表記）です。"
            f"開口の控除は {alias} にしか効かないため、この開口は型枠数量に反映されません。"
            f"部材の種別を {alias} に直すと控除されます"
        )
    return (
        f"この部材（{member_type}）では開口は型枠数量に反映されません"
        f"（反映対象は壁(WAL)・スラブ(SLB)のみ）。記録として保存しますが面積は減りません"
    )


def _to_response(opening: Opening, warning: str | None = None) -> OpeningResponse:
    return OpeningResponse(
        id=opening.id,
        member_id=opening.member_id,
        type=opening.type,
        name=opening.name,
        width=opening.width,
        height=opening.height,
        offset_x=opening.offset_x,
        offset_z=opening.offset_z,
        area=opening.area,
        is_deducted=opening.is_deducted or False,
        edge_area=opening.edge_area,
        geometry_2d=_get_geometry_2d_wkt(opening),
        warning=warning,
    )


# ============================================================
# エンドポイント
# ============================================================

@router.get("/members/{member_id}/openings", response_model=dict)
async def list_openings(
    member_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材の開口部一覧を取得"""
    member = await verify_member_access(db, member_id, org_id)

    result = await db.execute(
        select(Opening).where(Opening.member_id == member_id)
    )
    openings = result.scalars().all()

    # 既に登録済みの開口も「効いていない」ことを一覧で見えるようにする。
    # 追加時に一度警告を出しただけでは、後から画面を開いた人には分からない
    warning = unsupported_type_warning(member.type)
    reflected = warning is None

    return {
        "openings": [_to_response(o, warning) for o in openings],
        "total": len(openings),
        # 既存契約の維持: 「登録済みの開口が実際に無視されている」ときだけ非 null。
        # 画面はこれを警告バナー（強）として出す
        "warning": warning if openings else None,
        # 追加（2026-08-01 段階1-4 是正）: 開口が0件でも「この部材型では効かない」ことを
        # 事前に知らせるための素の事実。0件時は注意書き（弱）として出し、
        # 「登録してみたが何も起きない」を発生前に防ぐ
        "member_type": member.type,
        "is_quantity_reflected": reflected,
        "type_notice": warning,
        "ignored_count": 0 if reflected else len(openings),
    }


@router.post("/members/{member_id}/openings", response_model=OpeningResponse)
async def create_opening(
    member_id: UUID,
    opening_in: OpeningCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """開口部を追加"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を追加する権限がありません",
        )

    member = await verify_member_access(db, member_id, org_id)

    opening = Opening(
        member_id=member_id,
        type=opening_in.type,
        name=opening_in.name,
        width=opening_in.width,
        height=opening_in.height,
        offset_x=opening_in.offset_x,
        offset_z=opening_in.offset_z,
    )
    db.add(opening)
    await db.commit()
    await db.refresh(opening)

    # バックグラウンドで開口処理を再実行
    project_id = member.floor.project.id
    background_tasks.add_task(
        _recalculate_openings, db, member, project_id
    )

    return _to_response(opening, unsupported_type_warning(member.type))


@router.put("/openings/{opening_id}", response_model=OpeningResponse)
async def update_opening(
    opening_id: UUID,
    opening_in: OpeningCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """開口部を更新"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を編集する権限がありません",
        )

    opening = await verify_opening_access(db, opening_id, org_id)
    member = opening.member

    if member.is_locked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています",
        )

    opening.type = opening_in.type
    opening.name = opening_in.name
    opening.width = opening_in.width
    opening.height = opening_in.height
    opening.offset_x = opening_in.offset_x
    opening.offset_z = opening_in.offset_z

    await db.commit()
    await db.refresh(opening)

    project_id = member.floor.project.id
    background_tasks.add_task(
        _recalculate_openings, db, member, project_id
    )

    return _to_response(opening, unsupported_type_warning(member.type))


@router.delete("/openings/{opening_id}")
async def delete_opening(
    opening_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """開口部を削除"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を削除する権限がありません",
        )

    opening = await verify_opening_access(db, opening_id, org_id)
    member = opening.member

    if member.is_locked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="この部材はロックされています",
        )

    project_id = member.floor.project.id
    await db.delete(opening)
    await db.commit()

    background_tasks.add_task(
        _recalculate_openings, db, member, project_id
    )

    return {"message": "削除しました"}


# ============================================================
# ヘルパー: 開口処理の再実行
# ============================================================

async def _recalculate_openings(
    db: AsyncSession,
    member: Member,
    project_id: UUID,
):
    """開口処理 + effective_area更新を再実行"""
    from src.db.queries import spatial_queries as sq

    wall_thickness = member.depth or 0.18
    await OpeningProcessingService.process_openings(
        db, member.id, wall_thickness, project_id=project_id
    )
    await db.execute(sq.UPDATE_EFFECTIVE_AREAS, {"pid": str(project_id)})
    await db.commit()
