"""
計算詳細 API

開口処理、鉄筋計算、計算根拠の取得

翔理論準拠:
- 全ての計算ステップを可視化
- 公共建築数量積算基準に完全準拠
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    require_member_role,
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.core.exceptions import CalculationError, NotFoundError
from src.core.logger import get_logger
from src.db.models import Project, User
from src.db.queries import spatial_queries as sq
from src.services.calculation_reason_labels import reason_type_label
from src.services.estimation_service import EstimationService
from src.services.opening_service import OpeningProcessingService
from src.services.rebar_service import RebarCalculationService

router = APIRouter()
logger = get_logger(__name__)


# ============================================================
# IDOR対策
# ============================================================

async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


# ============================================================
# 開口処理 API
# ============================================================

@router.post("/projects/{project_id}/openings/process")
async def process_project_openings(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    プロジェクト全体の開口部を処理

    0.5㎡ルールに基づき、控除対象を判定し、
    小口面積を計算する

    Returns:
        - total_deduction: 総控除面積
        - members_with_openings: 開口を持つ部材一覧
        - reasons: 計算根拠リスト
    """
    await verify_project_access(db, project_id, org_id)

    try:
        result = await OpeningProcessingService.process_all_openings_for_project(
            db, project_id
        )
        # effective_area を更新（formwork - opening deductions）
        await db.execute(sq.UPDATE_EFFECTIVE_AREAS, {"pid": str(project_id)})
        await db.commit()
        return result
    except (CalculationError, NotFoundError):
        raise
    except Exception as e:
        logger.error("開口処理失敗", extra={"project_id": str(project_id), "error": str(e)}, exc_info=True)
        raise CalculationError(message="開口処理を完了できませんでした。時間をおいて再実行し、解決しない場合は管理者に連絡してください。")


# ============================================================
# 積算基準準拠 型枠計算
# ============================================================

@router.post("/projects/{project_id}/estimation/calculate")
async def calculate_estimation(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    公共建築数量積算基準に準拠した型枠面積計算

    SFCGAL 3D Boolean とは異なり、ルールベースの控除を適用:
    - 柱: 梁取付部 1.0m² 以下は控除しない
    - 壁: 開口 0.5m² 以下は控除しない
    - スラブ: 底面のみ
    """
    await verify_project_access(db, project_id, org_id)

    try:
        result = await EstimationService.calculate_project(db, project_id)
        return result
    except (CalculationError, NotFoundError):
        raise
    except Exception as e:
        logger.error("積算計算失敗", extra={"project_id": str(project_id), "error": str(e)}, exc_info=True)
        raise CalculationError(message="積算計算を完了できませんでした。時間をおいて再実行し、解決しない場合は管理者に連絡してください。")


# ============================================================
# 鉄筋計算 API
# ============================================================

class RebarCalculationRequest(BaseModel):
    """鉄筋計算リクエスト"""
    member_id: UUID
    main_bar_diameter: int = 22
    main_bar_quantity: int = 8
    stirrup_diameter: int = 10
    stirrup_spacing: float = 0.2


@router.post("/projects/{project_id}/rebar/calculate")
async def calculate_member_rebar(
    project_id: UUID,
    request: RebarCalculationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    部材の鉄筋を計算

    - 定着長さ（40d等）
    - 継手位置の自動割付
    - 質量計算

    Returns:
        鉄筋計算結果リスト
    """
    await verify_project_access(db, project_id, org_id)

    # 部材情報取得
    member_sql = text("""
        SELECT m.id, m.type, m.height
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE m.id = :member_id AND f.project_id = :project_id
    """)
    result = await db.execute(member_sql, {
        "member_id": request.member_id,
        "project_id": project_id
    })
    member = result.fetchone()

    if not member:
        raise HTTPException(status_code=404, detail="部材が見つかりません")

    try:
        results = await RebarCalculationService.calculate_member_rebar(
            db=db,
            member_id=member.id,
            member_type=member.type,
            member_height=member.height or 3.0,
            main_bar_diameter=request.main_bar_diameter,
            main_bar_quantity=request.main_bar_quantity,
            stirrup_diameter=request.stirrup_diameter,
            stirrup_spacing=request.stirrup_spacing,
        )

        return {
            "success": True,
            "member_id": str(member.id),
            "rebars": [
                {
                    "diameter": r.diameter,
                    "length": r.length,
                    "quantity": r.quantity,
                    "weight": r.weight,
                    "anchorage_length": r.anchorage_length,
                    "lap_splice_length": r.lap_splice_length,
                    "splice_count": r.splice_count,
                    "reasons": r.reasons,
                }
                for r in results
            ]
        }
    except (CalculationError, NotFoundError):
        raise
    except Exception as e:
        logger.error("鉄筋計算失敗", extra={"project_id": str(project_id), "member_id": str(request.member_id), "error": str(e)}, exc_info=True)
        raise CalculationError(message="鉄筋計算を完了できませんでした。時間をおいて再実行し、解決しない場合は管理者に連絡してください。")


# ============================================================
# 計算根拠 API
# ============================================================

@router.get("/projects/{project_id}/calculation-reasons")
async def get_calculation_reasons(
    project_id: UUID,
    member_id: UUID = None,
    calculation_type: str = None,
    limit: int = Query(500, ge=1, le=5000, description="1回に返す最大件数"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    計算根拠を取得

    全ての計算ステップをログとして参照可能
    監査対応用

    Args:
        member_id: 特定部材のみ取得
        calculation_type: 計算種別でフィルタ（formwork, opening_deduction, rebar）

    2026-08-01 段階1-4 是正:
        member_id / calculation_type は引数にあるのに SQL へ渡っておらず、
        絞り込みが一切効いていなかった（常に全件の先頭 100 行）。
        さらに件数は 100 固定で、超えた分は黙って落ちていた。
        1部材あたり複数行出るため、「開口を数量に反映していない」等の
        注意書きは 100 行の外に押し出されて誰にも読まれない状態だった。
        絞り込みを実際に適用し、全件数と打ち切りの有無を返して
        「見えている範囲が全部ではない」ことを画面が言えるようにする。
    """
    await verify_project_access(db, project_id, org_id)

    conditions = ["project_id = :project_id"]
    params: dict = {"project_id": project_id}
    if member_id is not None:
        conditions.append("member_id = :member_id")
        params["member_id"] = member_id
    if calculation_type:
        conditions.append("calculation_type = :calculation_type")
        params["calculation_type"] = calculation_type
    where_clause = " AND ".join(conditions)

    total = (await db.execute(
        text(f"SELECT count(*) FROM calculation_reasons WHERE {where_clause}"),
        params,
    )).scalar_one()

    sql = text(f"""
        SELECT
            id, member_id, calculation_type, rule_applied,
            input_values, output_value, reasoning, created_at
        FROM calculation_reasons
        WHERE {where_clause}
        ORDER BY created_at DESC, id
        LIMIT :limit
    """)
    result = await db.execute(sql, {**params, "limit": limit})
    rows = result.fetchall()

    return {
        "count": len(rows),
        "total": total,
        "limit": limit,
        # 表示件数が全体より少ない＝読めていない根拠がある、を画面が言えるようにする
        "truncated": total > len(rows),
        "reasons": [
            {
                "id": str(row.id),
                "member_id": str(row.member_id) if row.member_id else None,
                "calculation_type": row.calculation_type,
                # 画面に出す種類の名前（実務の言葉・名前の表は services/calculation_reason_labels.py の 1 か所）
                "type_label": reason_type_label(row.calculation_type),
                "rule_applied": row.rule_applied,
                "input_values": row.input_values,
                "output_value": row.output_value,
                "reasoning": row.reasoning,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }
