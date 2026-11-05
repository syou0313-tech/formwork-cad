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

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_member_editable,
    require_opening_editable,
    require_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Member, Opening, User
from src.services.calculation_constants import OPENING_AWARE_TYPES, resolve_small_opening_threshold
from src.services.member_geometry_refresh import run_with_own_session
from src.services.opening_input_review import review_wall_openings
from src.services.opening_service import OpeningProcessingService
from src.services.operation_log_service import (
    build_entry,
    log_operations,
    opening_snapshot,
)

router = APIRouter()

# 監査ログ（operation_logs）。開口は型枠面積を **控除する側**なので、
# 1つ足すだけで確定した数量が減る。誰が足した・消したかを必ず残す（2026-08-03 段階4-5）
AUDIT_TABLE = "openings"
ACTION_INSERT = "INSERT"
ACTION_UPDATE = "UPDATE"
ACTION_DELETE = "DELETE"


# ============================================================
# Schemas
# ============================================================

class OpeningCreate(BaseModel):
    """開口部作成リクエスト

    shape='circle'（2026-08-07 S9: マンホール等）は diameter 必須・width/height は
    サーバが diameter で埋める（2D/3D描画・境界枠の互換）。控除面積 area は
    サーバが π/4·d² を計算して保存する（人の入力値から機械が導く＝入力は直径だけ）。
    """
    type: str  # "WINDOW", "DOOR", "OTHER"
    name: str | None = None
    shape: str = "rect"          # 'rect' | 'circle'
    width: float | None = None   # rect のとき必須
    height: float | None = None  # rect のとき必須
    diameter: float | None = None  # circle のとき必須
    offset_x: float = 0.0
    offset_z: float = 0.0


class OpeningResponse(BaseModel):
    """開口部レスポンス"""
    id: UUID
    member_id: UUID
    type: str
    name: str | None = None
    shape: str | None = None
    diameter: float | None = None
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
    placement_warning: str | None = None


# ============================================================
# ヘルパー関数: IDOR対策用
# ============================================================

def _reject_if_member_locked(member: Member) -> None:
    """ロック済み部材への開口操作を拒否する（追加・更新・削除で共通）

    ロックは2種類あり、**どちらでも拒否する**（2026-08-03 段階4-4）:
        is_locked              … 人が個別に確定させた値
        is_locked_by_approval  … 案件が承認（確定）されたことによる凍結

    409 を返す理由: 権限の問題（403）ではなく、対象の状態が変更を受け付けない。
    """
    if member.is_locked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="この部材はロックされています（人が確定させた数量のため変更できません）",
        )
    if member.is_locked_by_approval:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="この部材は承認（確定）済みの案件に属するため変更できません。"
                   "変更するには先に承認を取り消してください",
        )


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


def _resolve_shape(opening_in: OpeningCreate) -> dict:
    """shape に応じて width/height/area/diameter を確定する（S9・2026-08-07）

    circle: 入力は直径だけ。width=height=diameter（描画・境界枠の互換）・
            area=π/4·d²（控除面積の SSoT。人の入力から機械が導く）
    rect:   従来どおり width/height 必須。area は保存しない（NULL）＝
            計算式の COALESCE(area, width*height) が従来値のまま働く
    """
    import math

    if not all(math.isfinite(v) for v in (opening_in.offset_x, opening_in.offset_z)):
        raise HTTPException(status_code=422, detail="開口の位置には有限の数値（m）を指定してください")
    shape = (opening_in.shape or "rect").lower()
    if shape == "circle":
        d = opening_in.diameter
        if d is None or not math.isfinite(d) or d <= 0 or not math.isfinite(math.pi / 4.0 * d * d):
            raise HTTPException(
                status_code=422,
                detail="円形開口には直径（diameter・m）を正の値で指定してください")
        return {"shape": "circle", "diameter": d, "width": d, "height": d,
                "area": math.pi / 4.0 * d * d}
    if shape != "rect":
        raise HTTPException(
            status_code=422,
            detail=f"開口の形状は 'rect' か 'circle' です（{opening_in.shape}）")
    if (opening_in.width is None or opening_in.height is None
            or not math.isfinite(opening_in.width) or not math.isfinite(opening_in.height)
            or opening_in.width <= 0 or opening_in.height <= 0
            or not math.isfinite(opening_in.width * opening_in.height)):
        raise HTTPException(
            status_code=422,
            detail="矩形開口には幅と高さ（m）を有限の正の値で指定してください")
    return {"shape": None, "diameter": None,
            "width": opening_in.width, "height": opening_in.height,
            "area": None}


def _to_response(opening: Opening, warning: str | None = None,
                 placement_warning: str | None = None) -> OpeningResponse:
    return OpeningResponse(
        id=opening.id,
        member_id=opening.member_id,
        type=opening.type,
        name=opening.name,
        shape=opening.shape,
        diameter=opening.diameter,
        width=opening.width,
        height=opening.height,
        offset_x=opening.offset_x,
        offset_z=opening.offset_z,
        area=opening.area,
        is_deducted=opening.is_deducted or False,
        edge_area=opening.edge_area,
        geometry_2d=_get_geometry_2d_wkt(opening),
        warning=warning,
        placement_warning=placement_warning,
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
    placement = review_wall_openings(member, openings)

    return {
        "openings": [_to_response(o, warning, placement.get(str(o.id))) for o in openings],
        "total": len(openings),
        "small_opening_threshold_m2": resolve_small_opening_threshold(member.floor.project.settings),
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
    _editable=Depends(require_member_editable),
):
    """開口部を追加"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を追加する権限がありません",
        )

    member = await verify_member_access(db, member_id, org_id)

    # ロック検査（2026-08-03 段階4-1 で追加）。
    # 更新・削除には元からあったが**追加だけ抜けていた**。開口は面積を控除する側なので、
    # 人が確定させた部材に開口を1つ足すだけで確定済みの数量が減る＝
    # 「ロックした値は動かない」という約束が追加経路だけ破れていた。
    _reject_if_member_locked(member)

    resolved = _resolve_shape(opening_in)
    opening = Opening(
        member_id=member_id,
        type=opening_in.type,
        name=opening_in.name,
        offset_x=opening_in.offset_x,
        offset_z=opening_in.offset_z,
        **resolved,
    )
    db.add(opening)
    await db.flush()
    project_id = member.floor.project.id
    # 追加と記録を同じトランザクションで確定させる（log_operations が commit する）
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_INSERT,
        target_table=AUDIT_TABLE,
        target_id=opening.id,
        target_name=opening.name,
        old_value=None,
        new_value=opening_snapshot(opening),
        ai_instruction=f"部材 {member.name} の開口",
    )])
    await db.refresh(opening)

    # バックグラウンドで開口処理を再実行
    _schedule_opening_recalculation(background_tasks, member, project_id)

    return _to_response(opening, unsupported_type_warning(member.type))


class OpeningBulkRow(OpeningCreate):
    """一括投入の1行（S9・2026-08-07）。count で同一仕様をN個に展開する

    実案件で「マンホールφ600×12」を1個ずつしか入れられなかった教訓への対応。
    展開はサーバ側（名前に -1..-N を付番）＝12回の操作を1回にする。
    """
    member_id: UUID
    count: int = 1


# 一括投入の上限（展開後の総数）。マンホール群でも数十個のオーダー
BULK_OPENING_LIMIT = 200


@router.post("/projects/{project_id}/openings/bulk")
async def bulk_create_openings(
    project_id: UUID,
    rows: list[OpeningBulkRow],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """開口の一括投入（count をサーバ側でN行展開・全件成功か全件拒否）"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を追加する権限がありません",
        )
    if not rows:
        raise HTTPException(status_code=400, detail="追加する開口がありません")

    total = sum(max(r.count, 0) for r in rows)
    if total <= 0:
        raise HTTPException(status_code=400, detail="count は 1 以上で指定してください")
    if total > BULK_OPENING_LIMIT:
        raise HTTPException(
            status_code=400,
            detail=f"一度に投入できる開口は展開後 {BULK_OPENING_LIMIT} 個までです"
                   f"（{total} 個が指定されました）")

    # 全行の部材を org スコープで検証してから作る（1件でも不正なら全件拒否）
    members: dict[UUID, Member] = {}
    errors: list[str] = []
    resolved_rows: list[tuple[OpeningBulkRow, dict]] = []
    for i, row in enumerate(rows, start=1):
        if row.count < 1:
            errors.append(f"{i}行目: count は 1 以上です（{row.count}）")
            continue
        try:
            resolved = _resolve_shape(row)
        except HTTPException as e:
            errors.append(f"{i}行目: {e.detail}")
            continue
        member = members.get(row.member_id)
        if member is None:
            member = (await db.execute(
                select(Member).options(
                    selectinload(Member.floor).selectinload(Floor.project))
                .where(Member.id == row.member_id)
            )).scalar_one_or_none()
            if (member is None
                    or member.floor.project.id != project_id
                    or member.floor.project.organization_id != org_id):
                errors.append(f"{i}行目: 部材が見つかりません")
                continue
            members[row.member_id] = member
        try:
            _reject_if_member_locked(member)
        except HTTPException as e:
            errors.append(f"{i}行目（{member.name}）: {e.detail}")
            continue
        resolved_rows.append((row, resolved))

    if errors:
        head = "。".join(errors[:5])
        raise HTTPException(
            status_code=400,
            detail=f"{len(errors)} 件の問題があるため1個も追加していません: {head}"
                   + ("ほか" if len(errors) > 5 else ""))

    created: list[Opening] = []
    log_entries = []
    warnings: list[str] = []
    for row, resolved in resolved_rows:
        member = members[row.member_id]
        w = unsupported_type_warning(member.type)
        if w and w not in warnings:
            warnings.append(w)
        for n in range(1, row.count + 1):
            name = (f"{row.name}-{n}" if row.name and row.count > 1
                    else row.name)
            opening = Opening(
                member_id=row.member_id,
                type=row.type,
                name=name,
                offset_x=row.offset_x,
                offset_z=row.offset_z,
                **resolved,
            )
            db.add(opening)
            created.append(opening)
    await db.flush()
    for opening in created:
        member = members[opening.member_id]
        log_entries.append(build_entry(
            user_id=current_user.id,
            project_id=project_id,
            action_type=ACTION_INSERT,
            target_table=AUDIT_TABLE,
            target_id=opening.id,
            target_name=opening.name,
            old_value=None,
            new_value=opening_snapshot(opening),
            ai_instruction=f"部材 {member.name} の開口（一括投入）",
        ))
    # 追加と記録は同じトランザクション（log_operations が commit する）
    await log_operations(db, log_entries)

    for member in members.values():
        _schedule_opening_recalculation(background_tasks, member, project_id)

    return {
        "message": f"開口を {len(created)} 個投入しました",
        "created": len(created),
        "member_count": len(members),
        # 「登録できたのに数量が動かない」を一括経路でも黙らせない
        "warnings": warnings,
    }


@router.put("/openings/{opening_id}", response_model=OpeningResponse)
async def update_opening(
    opening_id: UUID,
    opening_in: OpeningCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_opening_editable),
):
    """開口部を更新"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を編集する権限がありません",
        )

    opening = await verify_opening_access(db, opening_id, org_id)
    member = opening.member

    _reject_if_member_locked(member)

    before = opening_snapshot(opening)

    resolved = _resolve_shape(opening_in)
    opening.type = opening_in.type
    opening.name = opening_in.name
    opening.shape = resolved["shape"]
    opening.diameter = resolved["diameter"]
    opening.width = resolved["width"]
    opening.height = resolved["height"]
    opening.area = resolved["area"]
    opening.offset_x = opening_in.offset_x
    opening.offset_z = opening_in.offset_z

    # ensure_wkt_for_project はNULLまたは下端Zの変化で再生成する。
    # 横位置・幅・形状の訂正でも旧solidを再利用しないよう派生形状を無効化する。
    if any(before.get(key) != getattr(opening, key) for key in
           ("shape", "diameter", "width", "height", "offset_x", "offset_z")):
        opening.geometry = None
        opening.geometry_2d = None

    await db.flush()
    project_id = member.floor.project.id
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_UPDATE,
        target_table=AUDIT_TABLE,
        target_id=opening.id,
        target_name=opening.name,
        old_value=before,
        new_value=opening_snapshot(opening),
        ai_instruction=f"部材 {member.name} の開口",
    )])
    await db.refresh(opening)
    _schedule_opening_recalculation(background_tasks, member, project_id)

    return _to_response(opening, unsupported_type_warning(member.type))


@router.delete("/openings/{opening_id}")
async def delete_opening(
    opening_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_opening_editable),
):
    """開口部を削除"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="開口部を削除する権限がありません",
        )

    opening = await verify_opening_access(db, opening_id, org_id)
    member = opening.member

    _reject_if_member_locked(member)

    project_id = member.floor.project.id
    # 開口が消えると控除が消える＝数量が増える。消えた値を記録に残す
    removed = opening_snapshot(opening)
    opening_name = opening.name

    await db.delete(opening)
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_DELETE,
        target_table=AUDIT_TABLE,
        target_id=opening_id,
        target_name=opening_name,
        old_value=removed,
        new_value=None,
        ai_instruction=f"部材 {member.name} の開口",
    )])

    _schedule_opening_recalculation(background_tasks, member, project_id)

    return {"message": "削除しました"}


# ============================================================
# ヘルパー: 開口処理の再実行
# ============================================================

def _schedule_opening_recalculation(
    background_tasks: BackgroundTasks, member: Member, project_id: UUID,
) -> None:
    """要求のセッションと ORM を裏へ渡さない。値はここで評価して渡す。"""
    member_id = member.id
    wall_thickness = member.depth or 0.18

    async def run(db: AsyncSession) -> None:
        await _recalculate_openings(db, member_id, wall_thickness, project_id)

    background_tasks.add_task(run_with_own_session, "開口再計算", run)


async def _recalculate_openings(
    db: AsyncSession,
    member_id: UUID,
    wall_thickness: float,
    project_id: UUID,
):
    """開口の控除判定と根拠を更新する（process_openings が commit する）

    案件の全部材へ書かない。effective_area は積算実行の B 値の写しで、ここでは変わらない。
    全部材の行を書き直すと、同時に保存している利用者の更新が 40001 で失敗する。
    """
    await OpeningProcessingService.process_openings(
        db, member_id, wall_thickness, project_id=project_id
    )
