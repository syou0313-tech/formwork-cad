"""
通り芯 CRUD API (認証・IDOR対策済み)
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_floor_editable,
    require_grid_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Grid, Member, User
from src.services.member_evidence_review import invalidate_source_input
from src.services.operation_log_service import (
    build_entry,
    grid_snapshot,
    log_operations,
)

router = APIRouter()

# 監査ログ（operation_logs）。通り芯は梁・壁の長さを決める正典なので、
# 座標を 1 本動かすだけで数量と金額が動く。誰がどう動かしたかを残す（2026-08-03 段階4-5）
AUDIT_TABLE = "grids"
ACTION_INSERT = "INSERT"
ACTION_UPDATE = "UPDATE"
ACTION_DELETE = "DELETE"


# ============================================================
# Schemas
# ============================================================

class GridCreate(BaseModel):
    """通り芯作成リクエスト"""
    axis_type: str  # "X" or "Y"
    label: str
    coordinate: float


class GridResponse(BaseModel):
    """通り芯レスポンス"""
    id: UUID
    floor_id: UUID
    axis_type: str
    label: str
    coordinate: float


# ============================================================
# ヘルパー関数: IDOR対策用
# ============================================================

async def verify_floor_access(
    db: AsyncSession,
    floor_id: UUID,
    org_id: UUID,
) -> Floor:
    """階へのアクセス権限を検証 (IDOR対策)"""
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


async def verify_grid_access(
    db: AsyncSession,
    grid_id: UUID,
    org_id: UUID,
) -> Grid:
    """通り芯へのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Grid)
        .options(selectinload(Grid.floor).selectinload(Floor.project))
        .where(Grid.id == grid_id)
    )
    grid = result.scalar_one_or_none()
    if not grid:
        raise HTTPException(status_code=404, detail="通り芯が見つかりません")
    if grid.floor.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="通り芯が見つかりません")
    return grid



async def _reject_duplicate_label(
    db: AsyncSession, floor_id: UUID, axis_type: str, label: str,
    exclude_grid_id: UUID | None = None,
) -> None:
    """同一階・同一軸で同じラベルの通り芯を拒否する（2026-07-31）

    通り芯は梁・壁の長さを決める正典。ラベル→座標の解決は辞書で行うため、
    同じラベルが2本あると **後勝ちで片方が黙って採用され、間違った長さで
    計算が完走してしまう**（エラーにならないので人が気づけない）。
    階名が「階「1F」は既に存在します」で拒否されるのと同じ扱いに揃える。
    表記ゆれ（Ｘ３ / X-3 / X 3）は符号表と同じ規則で正規化してから比較する。
    """
    from src.services.member_schedule_service import normalize_symbol

    target = normalize_symbol(label or "")
    if not target:
        return
    rows = (await db.execute(
        select(Grid).where(Grid.floor_id == floor_id, Grid.axis_type == axis_type)
    )).scalars().all()
    for g in rows:
        if exclude_grid_id and g.id == exclude_grid_id:
            continue
        if normalize_symbol(g.label or "") == target:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"通り芯「{g.label}」は既にこの階に存在します"
                       f"（座標 {g.coordinate}m）。同じラベルが2本あると"
                       f"梁や壁の長さが取り違えられます",
            )


# ============================================================
# エンドポイント
# ============================================================

@router.get("/floors/{floor_id}/grids", response_model=dict)
async def list_grids(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """階の通り芯一覧を取得"""
    await verify_floor_access(db, floor_id, org_id)

    result = await db.execute(
        select(Grid)
        .where(Grid.floor_id == floor_id)
        .order_by(Grid.axis_type, Grid.coordinate)
    )
    grids = result.scalars().all()

    return {
        "grids": [
            GridResponse(
                id=g.id,
                floor_id=g.floor_id,
                axis_type=g.axis_type,
                label=g.label,
                coordinate=g.coordinate,
            )
            for g in grids
        ],
        "total": len(grids),
    }


@router.post("/floors/{floor_id}/grids", response_model=GridResponse)
async def create_grid(
    floor_id: UUID,
    grid_in: GridCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """通り芯を追加"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="通り芯を追加する権限がありません",
        )

    floor = await verify_floor_access(db, floor_id, org_id)

    # axis_type バリデーション
    if grid_in.axis_type not in ("X", "Y"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="axis_type は 'X' または 'Y' である必要があります",
        )

    await _reject_duplicate_label(db, floor_id, grid_in.axis_type, grid_in.label)

    grid = Grid(
        floor_id=floor_id,
        axis_type=grid_in.axis_type,
        label=grid_in.label,
        coordinate=grid_in.coordinate,
    )
    db.add(grid)
    await db.flush()
    # 追加と記録を同じトランザクションで確定させる（log_operations が commit する）
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=floor.project_id,
        action_type=ACTION_INSERT,
        target_table=AUDIT_TABLE,
        target_id=grid.id,
        target_name=grid.label,
        old_value=None,
        new_value=grid_snapshot(grid),
    )])
    await db.refresh(grid)

    return GridResponse(
        id=grid.id,
        floor_id=grid.floor_id,
        axis_type=grid.axis_type,
        label=grid.label,
        coordinate=grid.coordinate,
    )


# 一括追加の上限。実案件は30本＝実務は数十本のオーダーで、それを大きく超える
# リクエストは貼り付けミス（部材表を貼った等）の可能性が高い
BULK_GRID_LIMIT = 200


@router.post("/floors/{floor_id}/grids/bulk", response_model=dict)
async def bulk_create_grids(
    floor_id: UUID,
    grids_in: list[GridCreate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """通り芯の一括追加（S8・2026-08-06: Excel/表からの貼り付け投入）

    実案件で通り芯30本がUIから実質投入不能（1本ずつ）でスクリプト直挿しに
    なった教訓への対応。単発POSTと同じ重複拒否をリクエスト内の相互重複にも
    適用し、**1件でも不正があれば全体を拒否する**（何件目かを名指しして返す。
    部材bulkと同じ「まとめて拒否する以上、直す場所が分かる本文」の流儀）。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="通り芯を追加する権限がありません",
        )
    floor = await verify_floor_access(db, floor_id, org_id)

    if not grids_in:
        raise HTTPException(status_code=400, detail="追加する通り芯がありません")
    if len(grids_in) > BULK_GRID_LIMIT:
        raise HTTPException(
            status_code=400,
            detail=f"一度に追加できる通り芯は {BULK_GRID_LIMIT} 本までです"
                   f"（{len(grids_in)} 本が指定されました）")

    from src.services.member_schedule_service import normalize_symbol

    errors: list[str] = []
    seen: dict[tuple[str, str], int] = {}  # (axis, 正規化ラベル) -> 行番号
    for i, g in enumerate(grids_in, start=1):
        if g.axis_type not in ("X", "Y"):
            errors.append(f"{i}行目: axis_type は 'X' か 'Y' です（{g.axis_type}）")
            continue
        key = (g.axis_type, normalize_symbol(g.label or ""))
        if not key[1]:
            errors.append(f"{i}行目: ラベルが空です")
            continue
        if key in seen:
            errors.append(
                f"{i}行目: ラベル「{g.label}」が {seen[key]}行目と重複しています")
            continue
        seen[key] = i
        # 既存（DB）との重複は単発POSTと同一の判定・同一の文言
        try:
            await _reject_duplicate_label(db, floor_id, g.axis_type, g.label)
        except HTTPException as e:
            errors.append(f"{i}行目: {e.detail}")

    if errors:
        head = "。".join(errors[:5])
        raise HTTPException(
            status_code=400,
            detail=f"{len(errors)} 件の問題があるため1本も追加していません: {head}"
                   + ("ほか" if len(errors) > 5 else ""))

    rows = [Grid(floor_id=floor_id, axis_type=g.axis_type,
                 label=g.label, coordinate=g.coordinate) for g in grids_in]
    db.add_all(rows)
    await db.flush()
    # 1本ごとに監査ログ（追加と記録は同じトランザクション・log_operations が commit）
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=floor.project_id,
        action_type=ACTION_INSERT,
        target_table=AUDIT_TABLE,
        target_id=grid.id,
        target_name=grid.label,
        old_value=None,
        new_value=grid_snapshot(grid),
    ) for grid in rows])

    return {
        "message": f"通り芯を {len(rows)} 本追加しました",
        "created": len(rows),
        "grids": [GridResponse(
            id=g.id, floor_id=g.floor_id, axis_type=g.axis_type,
            label=g.label, coordinate=g.coordinate) for g in rows],
    }


@router.put("/grids/{grid_id}", response_model=GridResponse)
async def update_grid(
    grid_id: UUID,
    grid_in: GridCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_grid_editable),
):
    """通り芯を更新"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="通り芯を編集する権限がありません",
        )

    grid = await verify_grid_access(db, grid_id, org_id)

    if grid_in.axis_type not in ("X", "Y"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="axis_type は 'X' または 'Y' である必要があります",
        )

    await _reject_duplicate_label(db, grid.floor_id, grid_in.axis_type,
                                  grid_in.label, exclude_grid_id=grid.id)

    before = grid_snapshot(grid)
    # A grid move/rename changes the saved placement context, even when later
    # moved back. Invalidate the linked drawing proof in this same transaction.
    if before != {"axis_type": grid_in.axis_type, "label": grid_in.label, "coordinate": grid_in.coordinate}:
        linked = list((await db.execute(select(Member).where(
            (Member.grid_id_x == grid_id) | (Member.grid_id_y == grid_id)))).scalars().all())
        for member in linked:
            invalidate_source_input(member)

    grid.axis_type = grid_in.axis_type
    grid.label = grid_in.label
    grid.coordinate = grid_in.coordinate

    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=grid.floor.project_id,
        action_type=ACTION_UPDATE,
        target_table=AUDIT_TABLE,
        target_id=grid.id,
        target_name=grid.label,
        old_value=before,
        new_value=grid_snapshot(grid),
    )])
    await db.refresh(grid)

    return GridResponse(
        id=grid.id,
        floor_id=grid.floor_id,
        axis_type=grid.axis_type,
        label=grid.label,
        coordinate=grid.coordinate,
    )


@router.delete("/grids/{grid_id}")
async def delete_grid(
    grid_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_grid_editable),
):
    """通り芯を削除"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="通り芯を削除する権限がありません",
        )

    grid = await verify_grid_access(db, grid_id, org_id)

    # この通り芯を参照している部材があるか確認
    from src.db.models import Member
    ref_result = await db.execute(
        select(Member.id).where(
            (Member.grid_id_x == grid_id) | (Member.grid_id_y == grid_id)
        ).limit(1)
    )
    if ref_result.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="この通り芯を参照している部材があるため削除できません",
        )

    # 消えた通り芯の座標を残す（消えた後では「どこにあったか」を誰も確かめられない）
    removed = grid_snapshot(grid)
    project_id = grid.floor.project_id
    label = grid.label

    await db.delete(grid)
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id,
        project_id=project_id,
        action_type=ACTION_DELETE,
        target_table=AUDIT_TABLE,
        target_id=grid_id,
        target_name=label,
        old_value=removed,
        new_value=None,
    )])

    return {"message": "削除しました"}
