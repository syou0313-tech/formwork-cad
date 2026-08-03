"""実績照合 API（2026-07-29 フェーズ3-1: MVQ-2 ±3% の実測手段）

檀社長の過去の拾い実績（内訳書の数量）を登録し、システム採用値との差分%を出す。
±3% はロードマップの受入基準（100点の定義）そのもの。
実績は Project.settings["accuracy_actuals"] に保存し、再計算のたびに照合し直せる。
"""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Project, User
from src.services.quantity_read_service import QuantityReadService
from src.utils.jis_round import jis_round

logger = logging.getLogger(__name__)

router = APIRouter()

TOTAL_KEY = "合計"


class ActualsUpdate(BaseModel):
    actuals: dict[str, float | None] = Field(
        description="行ラベル→実績数量(m²)。None は登録解除。ラベルは照合レポートの label と同一")


async def _verify_project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    result = await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


def _system_rows(summary: dict) -> list[tuple[str, float]]:
    """照合対象の行（ラベル, システム採用値）を内訳書と同じ粒度で列挙"""
    rows: list[tuple[str, float]] = []
    for item in summary.get("by_classification", []) or []:
        rows.append((item.get("label", ""), float(item.get("formwork_area", 0))))
    for item in summary.get("special_formwork", []) or []:
        rows.append((item.get("label", ""), float(item.get("formwork_area", 0))))
    rows.append((TOTAL_KEY, float(summary.get("total_formwork", 0))))
    return rows


def _build_report(summary: dict, actuals: dict) -> dict:
    rows = []
    total_verdict = None
    for label, system in _system_rows(summary):
        actual = actuals.get(label)
        entry: dict = {"label": label, "system": jis_round(system, 2), "actual": actual}
        if actual is not None and actual > 0:
            diff = system - actual
            diff_pct = diff / actual * 100.0
            entry.update({
                "diff": jis_round(diff, 2),
                "diff_pct": round(diff_pct, 2),
                "within_3pct": abs(diff_pct) <= 3.0,
            })
            if label == TOTAL_KEY:
                total_verdict = entry["within_3pct"]
        rows.append(entry)
    checked = [r for r in rows if r.get("diff_pct") is not None]
    return {
        "rows": rows,
        "checked_count": len(checked),
        "ok_count": len([r for r in checked if r["within_3pct"]]),
        "total_within_3pct": total_verdict,
    }


@router.get("/projects/{project_id}/accuracy-check")
async def get_accuracy_check(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """登録済み実績とシステム採用値の照合レポート

    ## 閲覧で DB を書き換えない（2026-08-03 段階4 是正）
    旧実装は GET のまま `EstimationService.calculate_project` を呼んでいた。
    あの関数は calculation_reasons の A系統を DELETE → 再INSERT して commit するので、
    **承認（提出）済みの案件でもこの画面を開くだけで根拠レコードが別物に入れ替わった**
    （実測で id 集合が完全に別物になることを確認）。実績照合は「提出した数字と
    実績を突き合わせる」画面なので、比較対象は保存された確定値でなければ意味がない。
    帳票と同じ読み取り専用経路（QuantityReadService）へ差し替える。
    """
    project = await _verify_project(db, project_id, org_id)
    actuals = (project.settings or {}).get("accuracy_actuals", {})
    calc = await QuantityReadService.read_project_quantities(db, project_id)
    return _build_report(calc.get("summary", {}) or {}, actuals)


@router.put("/projects/{project_id}/accuracy-check")
async def update_accuracy_actuals(
    project_id: UUID,
    body: ActualsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """実績数量の登録（None で行の登録解除）→ 照合レポートを返す"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="実績を登録する権限がありません")
    project = await _verify_project(db, project_id, org_id)

    current = dict((project.settings or {}).get("accuracy_actuals", {}))
    for label, value in body.actuals.items():
        if value is None:
            current.pop(label, None)
        else:
            if not (0 <= value <= 1_000_000):
                raise HTTPException(status_code=400, detail=f"実績値が範囲外です: {label}")
            current[label] = float(value)

    project.settings = {**(project.settings or {}), "accuracy_actuals": current}
    flag_modified(project, "settings")
    await db.commit()

    # 実績値を保存しただけでは数量は変わらない。ここでも再計算せず保存値を読む
    calc = await QuantityReadService.read_project_quantities(db, project_id)
    return _build_report(calc.get("summary", {}) or {}, current)
