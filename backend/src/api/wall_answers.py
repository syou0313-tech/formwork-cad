"""壁の区間への人の答えの API（段A の A-2・2026-11-19）

    PUT /api/projects/{project_id}/wall-answers
        区間（階・壁の通り・両端の通り）ごとの答え（種類・腰壁と垂壁の高さ mm・腰壁の測り始め・理由）。kind が null なら外す
    GET /api/projects/{project_id}/wall-questions
        聞く区間の表（今の答え・軸組図の下書き＝推奨の答え・区間の今の状態）。読むだけ（C4・2026-11-21・
        `services/wall_questions.py`）

答えは案件の設定 wall_answers に持つが、案件の設定の更新（PUT /api/projects/{id}）からは書けない（watch_answers と同じ。
古い写しで答えが黙って戻るのを防ぐ）。書く入口はここ 1 つ。答えが変わると壁の数量が変わる（段A の A-3 で計算の流れが
答えから壁を作る）ので、要再計算の印を立て、誰が・いつ・何を答えたかを操作の記録に残す。印・答え・記録は同じ取引で確定する
（印を記録の後に立てると、要求の終わりで巻き戻る・反省の台帳 21）。
"""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from src.api.deps import get_current_org_id, get_current_user, get_db, require_project_editable
from src.api.reading_review import _project_for_update
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Project, User
from src.services import wall_answers
from src.services.operation_log_service import build_entry, log_operations
from src.services.wall_questions import wall_questions

router = APIRouter()


class WallAnswerItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    floor_id: UUID
    line: str = Field(min_length=1, max_length=wall_answers.MAX_NAME)
    start: str = Field(min_length=1, max_length=wall_answers.MAX_NAME)
    end: str = Field(min_length=1, max_length=wall_answers.MAX_NAME)
    # full・koshi・tare・koshi_tare。null は答えを外す
    kind: str | None = None
    koshi_mm: float | None = None
    tare_mm: float | None = None
    koshi_from: str | None = None
    # 壁の厚さ（任意・帯が無い区間・厚さが決められない区間で使う）
    thickness_mm: float | None = None
    # 一部だけの壁（任意・2026-11-23）: 壁の長さ・どちらの端から（区間の端の通りの名前）・その端からの空き（mm）
    length_mm: float | None = None
    offset_mm: float | None = None
    range_from: str | None = Field(default=None, max_length=wall_answers.MAX_NAME)
    reason: str = Field(default="", max_length=wall_answers.MAX_REASON)


class WallAnswersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[WallAnswerItem] = Field(min_length=1, max_length=200)


@router.get("/projects/{project_id}/wall-questions")
async def get_wall_questions(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """壁の区間ごとの質問の表を返す（読むだけ。承認済みの案件も読める）。他社の案件は 404"""
    project = (await db.execute(select(Project).where(Project.id == project_id)
                                .where(Project.organization_id == org_id))).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return await wall_questions(db, project_id, project.settings)


@router.put("/projects/{project_id}/wall-answers")
async def put_wall_answers(
    project_id: UUID,
    body: WallAnswersBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """壁の区間への答えを保存する。答えが変わったら要再計算の印を立てる。戻り値は保存後の答えの全部"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="壁の質問に答える権限がありません")
    # 他社の案件は require_project_editable が 404 で断る。同時の書込で片方の答えが消えないよう、行を取ってから読み直す
    project = await _project_for_update(db, project_id)
    floor_ids = {str(f) for f in (await db.execute(
        select(Floor.id).where(Floor.project_id == project_id))).scalars()}
    items = [item.model_dump() for item in body.answers]
    for item in items:
        item["floor_id"] = str(item["floor_id"])
        if item["floor_id"] not in floor_ids:
            raise HTTPException(status_code=422, detail="この案件に無い階への答えです")
    before = wall_answers.saved_answers(project.settings)
    try:
        saved, changed = wall_answers.merged(before, items, user_id=str(current_user.id),
                                             now=datetime.now(timezone.utc))
    except wall_answers.WallAnswerError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if changed:
        settings = dict(project.settings or {})
        if saved:
            settings[wall_answers.SETTING_KEY] = saved
        else:
            settings.pop(wall_answers.SETTING_KEY, None)
        project.settings = settings
        flag_modified(project, "settings")
        from src.services.calculation_staleness import mark_stale

        # 印は記録（log_operations が commit する）より前に立て、答え・記録と同じ取引で確定する
        project.calculation_stale_at = await mark_stale(db, project_id, wall_answers.STALE_REASON)
        project.calculation_stale_reason = wall_answers.STALE_REASON
        await db.flush()
        await log_operations(db, [build_entry(
            user_id=current_user.id, project_id=project_id, action_type="SETTINGS_UPDATE",
            target_table="projects", target_id=project_id, target_name=project.name,
            old_value={wall_answers.SETTING_KEY: {key: before.get(key) for key in changed}},
            new_value={wall_answers.SETTING_KEY: {key: saved.get(key) for key in changed}},
        )])
    return {"answers": saved, "changed": changed}
