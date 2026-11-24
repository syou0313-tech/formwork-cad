"""部材の値の出どころの API（読むだけ・2026-11-24・根拠の計画の段 1）

    GET /api/projects/{project_id}/value-sources
        案件の集計（組ごとの部材の数と㎡・値ごとの出どころの数）と、根拠の弱い部材の一覧
    GET /api/projects/{project_id}/value-sources?member_id=…（繰り返せる）
        選んだ部材の、値ごとの出どころ（組・図面・頁・位置・文字・決まり・人・日時）
    GET /api/projects/{project_id}/value-sources?all_members=true
        全部の部材の、値ごとの出どころ（答えの棚・帳票の確かめに使う）

判定は services/value_sources.py。数量・入力・記録は書き換えない。
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import Project, User
from src.services.calculation_service import CalculationService
from src.services.evidence_report import report_areas, with_areas
from src.services.value_sources import load_rows, summarize

router = APIRouter()
MAX_MEMBERS = 200


@router.get("/projects/{project_id}/value-sources")
async def get_value_sources(
    project_id: UUID,
    member_id: list[UUID] = Query(default_factory=list, max_length=MAX_MEMBERS),
    all_members: bool = False,
    weak_limit: int = Query(default=500, ge=0, le=5000),
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    project = (await db.execute(
        select(Project).where(Project.id == project_id).where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if project is None:
        # 他組織の案件は 404（存在を漏らさない。ほかの API と同じ扱い）
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    if member_id:
        rows = await load_rows(db, project_id, project.settings, member_id)
        if len(rows) != len(set(member_id)):
            raise HTTPException(status_code=404, detail="部材が見つかりません")
        return {"summary": None, "members": rows}
    # 面積は帳票と同じ採用値（未計算の部材は None）。保存された古い値を数量として数えない
    calculation = await CalculationService.calculate_project_formwork(db, project_id, save_history=False)
    rows = with_areas(await load_rows(db, project_id, project.settings), report_areas(calculation))
    return {"summary": summarize(rows, weak_limit), "members": rows if all_members else []}
