"""見張り（見落としの疑い）の API（計画の追記 9・2026-11-12）

    GET /api/projects/{project_id}/watch
        見落としの疑い（不足の見込みの大きい順）・確かめた項目の一覧・合計・見積条件の文。読むだけ（数量も設定も変えない）
    PUT /api/projects/{project_id}/watch/answers
        疑いへの答え（選択肢の値・理由）と、区切りの値の人の上書き（"threshold:<名前>"・理由が要る）。null は答えを外す

答えは案件の設定 watch_answers に持つが、案件の設定の更新（PUT /api/projects/{id}）からは書けない
（画面のあちこちが設定の全体を送り返すので、古い写しで答えが黙って戻るのを防ぐ）。書く入口はここ 1 つ。
答えは面積を変えないので要再計算の印は付けず、誰が・いつ・何を答えたかを操作の記録に残す。
"""
from datetime import datetime, timezone
import math
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from src.api.deps import get_current_org_id, get_current_user, get_db, require_project_editable
from src.api.reading_review import _project_for_update
from src.core.permissions import Role, has_permission
from src.db.models import Project, User
from src.services.operation_log_service import build_entry, log_operations
from src.services.watches import SETTING_ANSWERS, THRESHOLD_BOUNDS, THRESHOLD_PREFIX
from src.services.watches.service import run_watches

router = APIRouter()

MAX_SAVED_ANSWERS = 1000
CODE_CHANGED = "WATCH_CHANGED"


class WatchAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=200)
    # 選択肢の値（疑い）か数（区切りの値）。null は答えを外す
    answer: str | float | None = None
    reason: str = Field(default="", max_length=500)
    # 答えた時に画面が持っていた疑いの指紋。今の指紋と違えば断る（部材が変わった後の古い画面で答えない）
    fingerprint: str | None = Field(default=None, max_length=64)


class WatchAnswersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[WatchAnswer] = Field(min_length=1, max_length=50)


async def _project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """他組織の案件は 404（存在を漏らさない。ほかの API と同じ扱い）"""
    project = (await db.execute(
        select(Project).where(Project.id == project_id).where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


@router.get("/projects/{project_id}/watch")
async def get_watch(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    return await run_watches(db, await _project(db, project_id, org_id))


def _threshold_entry(item: WatchAnswer) -> Any:
    name = item.key[len(THRESHOLD_PREFIX):]
    bounds = THRESHOLD_BOUNDS.get(name)
    if bounds is None:
        raise HTTPException(status_code=422, detail=f"区切りの値の名前が違います（{name}）")
    if item.answer is None:
        return None
    if isinstance(item.answer, str) or not math.isfinite(float(item.answer)) \
            or not bounds[0] <= float(item.answer) <= bounds[1]:
        raise HTTPException(status_code=422, detail=f"区切りの値 {name} は {bounds[0]}〜{bounds[1]} の数にしてください")
    if not item.reason.strip():
        raise HTTPException(status_code=422, detail="区切りの値を直す時は、理由を書いてください")
    return float(item.answer)


@router.post("/projects/{project_id}/watch/read-words")
async def read_words(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """保管した図面の文字の手がかりを読む処理を頼む（AI を使わない・費用 0・202 と処理の番号）。

    読んだ手がかり（階段・パラペット・設備基礎・EV・デッキなど・図名・階の高さの注記）は、見張りの材料になる。
    同じ案件の処理が待ち・実行中なら、その番号を返す（2 回読まない）
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="図面の文字を読む権限がありません")
    await _project(db, project_id, org_id)
    from src.services.watches.drawing_words import start_reading

    try:
        task, started = await start_reading(db, project_id, org_id)
    except Exception as exc:  # noqa: BLE001 — 処理担当へ頼めない時は 503 で知らせる
        raise HTTPException(status_code=503, detail="図面の文字を読む処理を頼めませんでした。時間を置いて押し直してください") from exc
    return JSONResponse(status_code=202, content={
        "task_id": str(task.id), "status": task.status.value if hasattr(task.status, "value") else str(task.status),
        "started": started,
        "message": "図面の文字を読んでいます" if started else "図面の文字を読む処理は、すでに動いています"})


@router.put("/projects/{project_id}/watch/answers")
async def put_watch_answers(
    project_id: UUID,
    body: WatchAnswersBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """疑いへの答えと、区切りの値の上書きを保存する（面積は変えない・要再計算の印は付けない）"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="見落としの疑いに答える権限がありません")
    await _project(db, project_id, org_id)
    # 同時の書込で片方の答えが消えないよう、行を取ってから読み直す（承認済みになっていないかも見直す）
    project = await _project_for_update(db, project_id)
    current = {row["key"]: row for row in (await run_watches(db, project))["suspicions"]}
    before = dict((project.settings or {}).get(SETTING_ANSWERS) or {})
    saved = dict(before)
    now = datetime.now(timezone.utc).isoformat()
    for item in body.answers:
        if item.key.startswith(THRESHOLD_PREFIX):
            value, fingerprint = _threshold_entry(item), None
        elif item.answer is None:
            value, fingerprint = None, None   # 外すだけ（今の疑いに無い答えも外せる）
        else:
            row = current.get(item.key)
            if row is None:
                return JSONResponse(status_code=409, content={"error": {
                    "code": CODE_CHANGED, "message": "この疑いは今の部材では出ていません。見落としの疑いを開き直してください"}})
            if item.answer is not None and item.fingerprint is None:
                raise HTTPException(status_code=422, detail="答える時は、画面が見ていた疑いの指紋（fingerprint）を付けてください")
            if item.fingerprint is not None and item.fingerprint != row["fingerprint"]:
                return JSONResponse(status_code=409, content={"error": {
                    "code": CODE_CHANGED, "message": "部材や図面が変わり、この疑いの中身が変わりました。開き直してから答えてください"}})
            values = {option["value"] for option in row["options"]}
            if item.answer is not None and item.answer not in values:
                raise HTTPException(status_code=422, detail="答えは選択肢の中から選んでください")
            value, fingerprint = item.answer, row["fingerprint"]
        if value is None:
            saved.pop(item.key, None)
        else:
            saved[item.key] = {"answer": value, "reason": item.reason.strip(), "by": str(current_user.id),
                               "at": now, "fingerprint": fingerprint}
    # 今の疑いに無い答え（部材を足して疑いが消えたなど）は片付ける。区切りの値の上書きは残す。消した答えも記録に残る
    for key in [key for key in saved if not key.startswith(THRESHOLD_PREFIX) and key not in current]:
        saved.pop(key)
    if len(saved) > MAX_SAVED_ANSWERS:
        raise HTTPException(status_code=422, detail="答えが多すぎます。不要な答えを外してから、やり直してください")
    changed = {key for key in set(before) | set(saved) if before.get(key) != saved.get(key)}
    if changed:
        settings = dict(project.settings or {})
        if saved:
            settings[SETTING_ANSWERS] = saved
        else:
            settings.pop(SETTING_ANSWERS, None)
        project.settings = settings
        flag_modified(project, "settings")
        await db.flush()
        # 記録と答えを同じ取引で確定する（記録に失敗したら答えごと巻き戻る）
        await log_operations(db, [build_entry(
            user_id=current_user.id, project_id=project_id, action_type="SETTINGS_UPDATE",
            target_table="projects", target_id=project_id, target_name=project.name,
            old_value={SETTING_ANSWERS: {key: before.get(key) for key in sorted(changed)}},
            new_value={SETTING_ANSWERS: {key: saved.get(key) for key in sorted(changed)}},
        )])
    return await run_watches(db, project)
