"""見張り（見落としの疑い）の API（計画の追記 9・2026-11-12）

    GET /api/projects/{project_id}/watch
        見落としの疑い（不足の見込みの大きい順）・確かめた項目の一覧・合計・見積条件の文。読むだけ（数量も設定も変えない）
    PUT /api/projects/{project_id}/watch/answers
        疑いへの答え（選択肢の値・理由）と、区切りの値の人の上書き（"threshold:<名前>"・理由が要る）。null は答えを外す

    POST /api/projects/{project_id}/watch/fixes
        見張りの「直す」（2026-11-13・括弧つきの梁）。疑いが持つ直し方（部材の天端など）で部材を直す。部材の更新の
        決まった道（members._save_member_patches）を通すので、期待値の照合・操作の記録・要再計算の印が付く
    POST /api/projects/{project_id}/watch/fixes/{fix_id}/undo
        直した記録から取り消す（同じ道。直した後に部材が変わっていたら何も変えずに 409）

答えは案件の設定 watch_answers に持つが、案件の設定の更新（PUT /api/projects/{id}）からは書けない
（画面のあちこちが設定の全体を送り返すので、古い写しで答えが黙って戻るのを防ぐ）。書く入口はここ 1 つ。
答えは面積を変えないので要再計算の印は付けず、誰が・いつ・何を答えたかを操作の記録に残す。
直した記録（watch_fixes）も同じく保護するキーで、書く入口はここの 2 つだけ（部材の変更と同じ取引で書く）。
"""
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from src.api.deps import get_current_org_id, get_current_user, get_db, require_project_editable
from src.api.reading_review import _project_for_update
from src.core.permissions import Role, has_permission
from src.db.models import Member, Project, User
from src.services.operation_log_service import build_entry, log_operations
from src.services.watches import SETTING_ANSWERS, THRESHOLD_BOUNDS, THRESHOLD_PREFIX
from src.services.watches.fixes import (
    SETTING_FIXES, fixed_height_review, fixed_review, fixed_size_review, height_change, new_record, saved_fixes, with_fixed_values,
    with_record, with_undone,
)
from src.services.watches.floor_fill import KIND as FILL_KIND
from src.services.watches.equipment_fix import KEY as EQUIPMENT_KEY
from src.services.watches.column_stubs import FOUNDATION_LOCATION
from src.services.watches.plan_sections import KIND as SECTIONS_KIND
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
    """疑いへの答えと、区切りの値の上書きを保存する（面積は変えない）。

    要再計算の印は付けない。ただし最下階の柱の答えのうち数量を変える種類（天端が 2 通り・基礎の天端が上・基礎が入力に無い）
    を変えた時は、計算がその答えで柱の下端を決めるので要再計算の印を立てる（2026-11-14）。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="見落としの疑いに答える権限がありません")
    await _project(db, project_id, org_id)
    # 同時の書込で片方の答えが消えないよう、行を取ってから読み直す（承認済みになっていないかも見直す）
    project = await _project_for_update(db, project_id)
    result = await run_watches(db, project)
    current = {row["key"]: row for row in result["suspicions"]}
    before = dict((project.settings or {}).get(SETTING_ANSWERS) or {})
    saved = dict(before)
    now = datetime.now(timezone.utc).isoformat()
    for item in body.answers:
        if item.key.startswith(THRESHOLD_PREFIX):
            value, fingerprint = _threshold_entry(item), None
        elif item.answer is None and (item.key not in current or item.fingerprint is None):
            value, fingerprint = None, None   # 外すだけ（今の疑いに無い答えも外せる）
        else:
            row = current.get(item.key)
            if row is None:
                return JSONResponse(status_code=409, content={"error": {
                    "code": CODE_CHANGED, "message": "この疑いは今の部材では出ていません。見落としの疑いを開き直してください"}})
            if item.answer is not None and item.fingerprint is None:
                raise HTTPException(status_code=422, detail="答える時は、画面が見ていた疑いの指紋（fingerprint）を付けてください")
            expected = row.get("answer_fingerprint") or row["fingerprint"]
            if item.fingerprint is not None and item.fingerprint != expected:
                return JSONResponse(status_code=409, content={"error": {
                    "code": CODE_CHANGED, "message": "部材や図面が変わり、この疑いの中身が変わりました。開き直してから答えてください"}})
            values = {option["value"] for option in row["options"]}
            if item.answer is not None and item.answer not in values:
                raise HTTPException(status_code=422, detail="答えは選択肢の中から選んでください")
            value, fingerprint = item.answer, expected
        if value is None:
            saved.pop(item.key, None)
        else:
            saved[item.key] = {"answer": value, "reason": item.reason.strip(), "by": str(current_user.id),
                               "at": now, "fingerprint": fingerprint}
    # 今の疑いに無い答え（部材を足して疑いが消えたなど）は片付ける。区切りの値の上書きは残す。消した答えも記録に残る
    # 検査に失敗して行が返らなかった時は、他の質問に答えてもその行の回答を失わない。
    if not result.get("failed_watches"):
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
        # 数量を変える答え（最下階の柱）は要再計算の印を立てる。印は記録（log_operations が commit する）より前に立て、
        # 答え・記録と同じ取引で確定する。記録の後に立てると、その後に commit が無く（get_db は commit せずに閉じる）
        # 要求の終わりで巻き戻り、次の計算がキャッシュで省かれて答えが数量に効かない（2026-11-14 実画面で見つけた。
        # 試験の client は同じ取引を開いたまま渡すので、巻き戻らない印が見えて通っていた）
        quantity_keys = sorted(key for key in changed if _changes_column_quantities(key))
        if quantity_keys:
            from src.services.calculation_staleness import mark_stale

            # セッションは expire_on_commit=False。ORM の project も揃えないと、応答の見張り（run_watches）が
            # 要再計算の印の無い古い値で動き、数量が最新に見える（mark_stale の docstring・2026-11-14 レビュー）
            stale_reason = "最下階の柱の答え"
            project.calculation_stale_at = await mark_stale(db, project_id, stale_reason)
            project.calculation_stale_reason = stale_reason
        await db.flush()
        # 記録と答え（と要再計算の印）を同じ取引で確定する（記録に失敗したら答えごと巻き戻る）
        await log_operations(db, [build_entry(
            user_id=current_user.id, project_id=project_id, action_type="SETTINGS_UPDATE",
            target_table="projects", target_id=project_id, target_name=project.name,
            old_value={SETTING_ANSWERS: {key: before.get(key) for key in sorted(changed)}},
            new_value={SETTING_ANSWERS: {key: saved.get(key) for key in sorted(changed)}},
        )])
    return await run_watches(db, project)


def _changes_column_quantities(key: str) -> bool:
    """答えが柱の下端（数量）を変える最下階の柱の問いか（鍵は lowest_column:<種類>:<階>）。画面の知らせと同じ決まり"""
    from src.services.watches.lowest_columns import answer_changes_quantities

    return answer_changes_quantities(key)


VALUE_LIMIT_M = 10.0   # 「その他の値」の天端の範囲（階の床から ±10m）


class WatchFixBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=200)
    # 直す時に画面が持っていた疑いの指紋。今の指紋と違えば断る（部材が変わった後の古い画面で直さない）
    fingerprint: str = Field(min_length=1, max_length=64)
    answer_fingerprint: str | None = Field(default=None, min_length=1, max_length=64)
    # 「その他の値」: 階の床からの天端（m）。値を入れて直せる疑い（fix.value）だけが受ける（床板の天端の質問・2026-11-13）
    value_m: float | None = Field(default=None, ge=-VALUE_LIMIT_M, le=VALUE_LIMIT_M, allow_inf_nan=False)
    # 部材を作る「直す」（床の候補・2026-11-13）: 作らない区画の鍵（区画を選べる質問だけ）と、厚さが読めない時の厚さ（m）
    skip: list[str] = Field(default_factory=list, max_length=5000)
    thickness_m: float | None = Field(default=None, ge=0.03, le=1.5, allow_inf_nan=False)
    # 設備基礎の質問の答え（C5・2026-11-22）: 階ごとの寸法と個数。設備基礎の部材を作る（設備基礎の質問だけが受ける）
    equipment: list["EquipmentAnswer"] = Field(default_factory=list, max_length=50)
    # 伏図の頁の断面の図の質問の答え（決定 16・2026-11-24）: 別の図面で数えた腰壁・立上りの階・長さ・高さ・厚さ。
    # 両面の型枠の壁（HRW）を作る（その質問だけが受ける）
    walls: list["WallAnswer"] = Field(default_factory=list, max_length=50)


class WallAnswer(BaseModel):
    """腰壁・立上り 1 行の答え（階・長さ・高さ・厚さ m）。名前を省くと「腰壁 L…×H…×t…」。side_class は側面の区分
    （化粧打放など・案件の区分の一覧から。省くと区分なし＝普通の型枠）"""
    model_config = ConfigDict(extra="forbid")

    floor_id: UUID
    length_m: float = Field(ge=0.1, le=2000.0, allow_inf_nan=False)
    height_m: float = Field(ge=0.05, le=6.0, allow_inf_nan=False)
    thickness_m: float = Field(ge=0.05, le=1.0, allow_inf_nan=False)
    name: str | None = Field(default=None, max_length=40)
    side_class: str | None = Field(default=None, max_length=40)


class EquipmentAnswer(BaseModel):
    """設備基礎 1 種類の答え（階・幅・奥行・高さ m・個数）。名前を省くと「設備基礎 600×600×H600」"""
    model_config = ConfigDict(extra="forbid")

    floor_id: UUID
    width_m: float = Field(ge=0.1, le=30.0, allow_inf_nan=False)
    depth_m: float = Field(ge=0.1, le=30.0, allow_inf_nan=False)
    height_m: float = Field(ge=0.05, le=3.0, allow_inf_nan=False)
    count: int = Field(ge=1, le=300)
    name: str | None = Field(default=None, max_length=40)


WatchFixBody.model_rebuild()


def _changed(message: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"error": {"code": CODE_CHANGED, "message": message}})


async def _remember(db: AsyncSession, project_id: UUID, actor_id: UUID, change, summary: dict) -> list[dict]:
    """直した記録（watch_fixes）を、部材の変更と同じ取引で書き、操作の記録の行を返す（_save_member_patches の before_commit）"""
    project = await _project_for_update(db, project_id)
    settings = dict(project.settings or {})
    before = len(saved_fixes(settings))
    settings[SETTING_FIXES] = change(settings)
    project.settings = settings
    flag_modified(project, "settings")
    await db.flush()
    return [build_entry(user_id=actor_id, project_id=project_id, action_type="SETTINGS_UPDATE", target_table="projects",
                        target_id=project_id, target_name=project.name,
                        old_value={SETTING_FIXES: {"records": before}}, new_value={SETTING_FIXES: summary})]


@router.post("/projects/{project_id}/watch/fixes")
async def post_watch_fix(
    project_id: UUID,
    body: WatchFixBody,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """見張りの「直す」。疑いの直し方（fix）で部材を直し、直した記録を残す（全部か無か）。

    直した部材は入力が変わるので、確認の印が外れ（読取確認で確かめ直す）、要再計算になる。取り消しは /undo
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="部材を直す権限がありません")
    from src.api.members import MemberChangeConflict, MemberChanges, MemberPatchRequest, _save_member_patches

    actor_id = current_user.id
    project = await _project(db, project_id, org_id)
    if body.key.startswith(f"{SECTIONS_KIND}:") or body.walls:
        if not body.key.startswith(f"{SECTIONS_KIND}:"):
            raise HTTPException(status_code=422, detail="この疑いは腰壁・立上りの長さと高さを入れて直せません")
        return await _create_section_walls_fix(db, background_tasks, project_id, org_id, actor_id, body)
    if body.key == EQUIPMENT_KEY or body.equipment:
        if body.key != EQUIPMENT_KEY:
            raise HTTPException(status_code=422, detail="この疑いは設備基礎の寸法を入れて直せません")
        return await _create_equipment_fix(db, background_tasks, project_id, org_id, actor_id, body)
    if body.key.startswith(f"{FILL_KIND}:"):
        # 部材を作る「直す」（床の候補）。案件の行の鍵を取ってから見張りを読み直し、二重に作らない（鍵の前には読まない。
        # 大きな案件で見張りを 3 回流さないように）
        return await _create_fix(db, background_tasks, project_id, org_id, actor_id, body)
    row = {item["key"]: item for item in (await run_watches(db, project))["suspicions"]}.get(body.key)
    if row is None:
        return _changed(GONE_MESSAGE)
    if row["fingerprint"] != body.fingerprint:
        return _changed(CHANGED_MESSAGE)
    if body.skip or body.thickness_m is not None:
        raise HTTPException(status_code=422, detail="この疑いは区画や厚さを選んで直せません")
    plan = (row.get("fix") or {}).get("members") or []
    if not plan:
        raise HTTPException(status_code=422, detail="この疑いは「直す」で直せません。答えを選んでください")
    if body.value_m is not None:
        if (row.get("fix") or {}).get("value") is not True:
            raise HTTPException(status_code=422, detail="この疑いは値を入れて直せません。「直す」か答えを選んでください")
        from src.services.watches.slab_tops import level_text

        value = round(float(body.value_m), 4)
        # 書き方は質問の選択肢と同じ（「2FL-450」。階の名前が分からなければ「階の床から -450」）
        because = (f"床板の天端の質問の答え「その他の値」"
                   f"（{level_text({'name': (row.get('fix') or {}).get('floor')}, value)}）")
        plan = [{**item, "to_m": value, "because": because} for item in plan]
    members = {str(member.id): member for member in (await db.execute(
        select(Member).where(Member.id.in_([UUID(item["id"]) for item in plan])))).scalars().all()}
    if len(members) != len(plan):
        return _changed("直す部材の一部が見つかりません。見落としの疑いを開き直してください")
    now = datetime.now(timezone.utc)
    entries, items = [], []
    for item in plan:
        member = members[item["id"]]
        review = (member.properties or {}).get("input_review")
        before = dict(review) if isinstance(review, dict) else None
        # 取り消しで元に戻すための、直す前の中心の高さ（直した後の値は、保存の後に remember が足す）
        entry = {"id": item["id"], "name": item.get("name"), "floor_id": item.get("floor_id"),
                 "before": before, "from_m": item.get("from_m"), "to_m": item.get("to_m"),
                 "before_z": {"pos_z": member.pos_z, "offset_z": member.offset_z}}
        if item.get("change") == "height":
            # せいを直す（梁のせいの和の書き方）。天端はそのまま、下へ延ばす
            after = fixed_height_review(before, item, now.isoformat())
            change, expected = height_change(member, after, float(item["to_m"]))
            if abs(float(member.height or 0.0) - float(item["from_m"])) > 1e-6:
                return _changed("直す前に部材のせいが変わりました。見落としの疑いを開き直してください")
            entry["before_height"], entry["after_height"] = float(member.height), float(item["to_m"])
        elif item.get("change") == "column_base":
            # 高さ 0 の柱を基礎柱の区間にする（高さの無い柱の下の基礎柱・2026-11-24）。天端を基礎梁の上面（採用の高さの
            # 記録）に、高さを独立基礎の上面までにする。中心は保存の処理が採用の高さの記録から換算し直す
            if abs(float(member.height or 0.0) - float(item["from_height_m"])) > 1e-6:
                return _changed("直す前に柱の高さが変わりました。見落としの疑いを開き直してください")
            after = with_fixed_values(fixed_review(before, item, now.isoformat()), height=item["to_height_m"])
            change = {"height": float(item["to_height_m"])}
            expected = {"height": member.height}
            entry["before_height"], entry["after_height"] = float(member.height or 0.0), float(item["to_height_m"])
            # 帳票の行は既定で基礎部（基礎柱は基準の基礎の区分の下にある柱・2026-11-24 翔さん決定 04:1x・問 C-009 の 2）。
            # 案件で地上部の行にしたい時は、部材表の部位区分で戻せる（直す前の区分は記録に残し、取り消しで戻す）
            target = item.get("to_location") or FOUNDATION_LOCATION
            current = getattr(member.location_type, "value", member.location_type)
            if current != target:
                change["location_type"] = target
                expected["location_type"] = current
                entry["before_location"], entry["after_location"] = current, target
        elif item.get("change") == "size":
            # 独立基礎の幅と奥行を伏図の寸法線の値にする（2026-11-24）。中心と高さは動かさない
            if (abs(float(member.width or 0.0) - float(item["from_w_m"])) > 1e-6
                    or abs(float(member.depth or 0.0) - float(item["from_d_m"])) > 1e-6):
                return _changed("直す前に基礎の縦横が変わりました。見落としの疑いを開き直してください")
            after = fixed_size_review(before, item, now.isoformat())
            change = {"width": float(item["to_w_m"]), "depth": float(item["to_d_m"])}
            expected = {"width": member.width, "depth": member.depth}
            entry["before_dims"] = {"width": float(member.width), "depth": float(member.depth)}
            entry["after_dims"] = dict(change)
        else:
            after = fixed_review(before, item, now.isoformat())
            change, expected = {}, {}
        entry["after"] = after
        entries.append(entry)
        items.append((UUID(item["id"]), MemberPatchRequest(
            changes=MemberChanges(properties={"input_review": after}, **change),
            expected={"properties": {"input_review": before}, **expected}), None))
    record = new_record(row, entries, actor_id, now)
    if body.value_m is not None:
        # 「その他の値」で直した時は、入れた値を記録の内訳の先頭に残す（取り消しの画面で何を入れたか分かるように）
        record["details"] = [plan[0]["because"]] + list(record.get("details") or [])[:19]

    async def remember(applied) -> list[dict]:
        saved = {str(entry.member.id): entry.member for entry in applied}
        for entry in entries:
            member = saved.get(entry["id"])
            if member is not None:
                entry["after_z"] = {"pos_z": member.pos_z, "offset_z": member.offset_z}
        return await _remember(db, project_id, actor_id, lambda settings: with_record(settings, record),
                               {"added": record["id"], "key": record["key"], "members": len(entries)})

    try:
        _responses, updated = await _save_member_patches(
            db, background_tasks, project_id=project_id, org_id=org_id, actor_id=actor_id, items=items,
            before_commit=remember)
    except MemberChangeConflict:
        return _changed("直す前に部材が変わりました。見落としの疑いを開き直してください")
    result = await run_watches(db, await _project(db, project_id, org_id))
    result["fixed"] = {"id": record["id"] if updated else None, "count": updated,
                       "floor_ids": sorted({str(entry["floor_id"]) for entry in entries if entry.get("floor_id")})}
    return result


GONE_MESSAGE = "この疑いは今の部材では出ていません。見落としの疑いを開き直してください"
CHANGED_MESSAGE = "部材や図面が変わり、この疑いの中身が変わりました。開き直してから直してください"


class _Changed(Exception):
    """取引の中で、疑いの中身が変わっていた・無くなっていた（409 にする。理由の文を持つ）"""

    def __init__(self, message: str = CHANGED_MESSAGE):
        super().__init__(message)
        self.message = message


async def _create_fix(db: AsyncSession, background_tasks: BackgroundTasks, project_id: UUID, org_id: UUID, actor_id: UUID,
                      body: WatchFixBody):
    """部材を作る「直す」（床の候補・2026-11-13）。全部か無か。

    案件の行の鍵を取ってから見張りを読み直し、指紋を比べてから作る（同じ質問に同時に 2 回答えても 1 回だけ作る。
    作った床板は次の読み直しで「今ある床板」になり、その区画は候補から外れる）。作った部材は未確認・印 watch_fill つき。
    操作の記録（部材ごと）と直した記録（作った部材の番号と値）を同じ取引で確定する（要再計算の印も付く）"""
    from src.api.members import MemberCreate, _project_write_lock, _run_member_write, build_created_member
    from src.db.models import Floor
    from src.services.operation_log_service import member_snapshot
    from src.services.member_geometry_refresh import schedule_geometry_refresh
    from src.services.watches.floor_fill import WATCH_FILL

    async def work():
        project = await _project_for_update(db, project_id)
        row = {item["key"]: item for item in (await run_watches(db, project))["suspicions"]}.get(body.key)
        if row is None:
            raise _Changed(GONE_MESSAGE)
        if row["fingerprint"] != body.fingerprint:
            raise _Changed()
        fix = row.get("fix") or {}
        plan = fix.get("create") or []
        if not plan:
            raise HTTPException(status_code=422, detail="この疑いは「直す」で直せません。答えを選んでください")
        if body.value_m is not None:
            raise HTTPException(status_code=422, detail="この疑いは値を入れて直せません。「直す」か答えを選んでください")
        skip = set(body.skip)
        if skip and not fix.get("choose"):
            raise HTTPException(status_code=422, detail="この質問は区画を選べません")
        if skip - {item["key"] for item in plan}:
            raise _Changed()
        items = [item for item in plan if item["key"] not in skip]
        if not items:
            raise HTTPException(status_code=422, detail="足す区画がありません（すべて外されています）")
        if fix.get("thickness_required") and body.thickness_m is None:
            raise HTTPException(status_code=422, detail="厚さが図面から読めないので、厚さを入れてください")
        if not fix.get("thickness_required") and body.thickness_m is not None:
            raise HTTPException(status_code=422, detail="この質問は厚さを入れて直せません（図面から読めた厚さで作ります）")
        floors = {str(f.id): f for f in (await db.execute(select(Floor).where(Floor.project_id == project_id))).scalars()}
        record_id = str(__import__("uuid").uuid4())
        made = []
        for item in items:
            floor = floors.get(str(item.get("floor_id")))
            if floor is None:
                raise _Changed()
            x0, y0, x1, y1 = (float(item[k]) for k in ("x0", "y0", "x1", "y1"))
            top = float(item["top_m"])
            if item.get("part") == "upstand":
                height = round(top - float(item["bottom_m"]), 4)
            else:
                height = round(float(body.thickness_m if fix.get("thickness_required") else item["thickness"]), 4)
            note = f"{item['because']}（見張りの答えで作った）"
            if item.get("part") == "upstand":
                note += "。幅は基礎梁と同じ・高さは床板の下端まで、の前提で足した（違う時は読取確認で直す）"
            m_in = MemberCreate(
                type=item["type"], name=item["name"], width=round(x1 - x0, 4), depth=round(y1 - y0, 4), height=height,
                pos_x=round((x0 + x1) / 2, 4), pos_y=round((y0 + y1) / 2, 4), pos_z=round(top - height / 2, 4),
                properties={"input_review": {"basis": "design", "note": note[:MAX_NOTE_LENGTH], "level_datum": "floor",
                                             "level_value_m": top, "level_reference": "top",
                                             "dimensions_checked": False, "position_checked": False}})
            member = await build_created_member(db, floor.id, project_id, m_in, actor_id)
            # 作った部材の印は画面から書けない鍵なので、作った後にサーバーが付ける（human_properties は受け付けない）
            member.properties = {**(member.properties or {}), WATCH_FILL: {
                "fix": record_id, "key": item["key"], "part": item.get("part"), "question": row["key"], "of": item.get("of")}}
            made.append((member, item))
        db.add_all([member for member, _item in made])
        await db.flush()
        # 取り消しの前に比べる値は、DB に入った値で取る（DB の既定値・トリガの値も含め、取り消しの読み直しと同じ形）
        (await db.execute(select(Member).where(Member.id.in_([member.id for member, _item in made]))
                          .execution_options(populate_existing=True))).scalars().all()
        created = [{"id": str(member.id), "name": member.name, "floor_id": str(member.floor_id), "part": item.get("part"),
                    "key": item["key"], "snapshot": _created_snapshot(member)} for member, item in made]
        record = new_record(row, [], actor_id, datetime.now(timezone.utc), created=created, record_id=record_id)
        extra = await _remember(db, project_id, actor_id, lambda settings: with_record(settings, record),
                                {"added": record["id"], "key": record["key"], "created": len(created)})
        await log_operations(db, extra + [build_entry(
            user_id=actor_id, project_id=project_id, action_type="INSERT", target_table="members",
            target_id=member.id, target_name=member.name, old_value=None, new_value=member_snapshot(member),
        ) for member, _item in made])
        return record, {member.id for member, _item in made}

    await db.rollback()
    try:
        async with _project_write_lock(project_id):
            record, ids = await _run_member_write(db, work)
    except _Changed as changed:
        return _changed(changed.message)
    schedule_geometry_refresh(background_tasks, project_id, ids)
    result = await run_watches(db, await _project(db, project_id, org_id))
    result["fixed"] = {"id": record["id"], "count": len(record["created"]),
                       "floor_ids": sorted({entry["floor_id"] for entry in record["created"]})}
    return result



def _plan_rect(member) -> tuple[float, float, float, float]:
    """部材の平面の箱（積算の接しと同じ「中心±幅/2・奥行/2」と、輪郭があればその外形の箱を合わせた物）"""
    x, y = float(member.pos_x or 0.0), float(member.pos_y or 0.0)
    w, d = float(member.width or 0.0), float(member.depth or 0.0)
    rect = [x - w / 2, y - d / 2, x + w / 2, y + d / 2]
    if member.geometry is not None:
        from geoalchemy2.shape import to_shape

        try:
            gx0, gy0, gx1, gy1 = to_shape(member.geometry).bounds
            rect = [min(rect[0], gx0), min(rect[1], gy0), max(rect[2], gx1), max(rect[3], gy1)]
        except Exception:
            pass
    return rect[0], rect[1], rect[2], rect[3]


async def _create_equipment_fix(db: AsyncSession, background_tasks: BackgroundTasks, project_id: UUID, org_id: UUID,
                                actor_id: UUID, body: WatchFixBody):
    """設備基礎の質問の答えで設備基礎の部材を作る（C5・2026-11-22）。全部か無か・取り消しは床の候補と同じ道。

    階ごとの寸法と個数を受けて、型 FND・区分「設備基礎」の部材を作る。位置は図面から読んでいないので、ほかの部材に
    接しない所に仮に置く（watches/equipment_fix.py）。作った部材は未確認（寸法も位置も確かめていない）・印 watch_fill つき"""
    from src.api.members import MemberCreate, _project_write_lock, _run_member_write, build_created_member
    from src.db.models import Floor
    from src.services.operation_log_service import member_snapshot
    from src.services.member_geometry_refresh import schedule_geometry_refresh
    from src.services.watches.equipment_fix import (
        MAX_BLOCKS, PART, bounds_of, overlaps_height, place_blocks, size_text,
    )
    from src.services.watches.floor_fill import WATCH_FILL

    if not body.equipment:
        raise HTTPException(status_code=422, detail="設備基礎の階・幅・奥行・高さ・個数を入れてください")
    if body.skip or body.thickness_m is not None or body.value_m is not None or body.walls:
        raise HTTPException(status_code=422, detail="この質問は寸法と個数だけを入れて直します")
    if sum(entry.count for entry in body.equipment) > MAX_BLOCKS:
        raise HTTPException(status_code=422, detail=f"1 回に作れる設備基礎は {MAX_BLOCKS} 個までです")

    async def work():
        project = await _project_for_update(db, project_id)
        row = {item["key"]: item for item in (await run_watches(db, project))["suspicions"]}.get(body.key)
        if row is None:
            raise _Changed(GONE_MESSAGE)
        if row["fingerprint"] != body.fingerprint:
            raise _Changed()
        if not (row.get("fix") or {}).get("equipment"):
            raise HTTPException(status_code=422, detail="この疑いは設備基礎の寸法を入れて直せません")
        floors = {str(f.id): f for f in (await db.execute(select(Floor).where(Floor.project_id == project_id))).scalars()}
        if any(str(entry.floor_id) not in floors for entry in body.equipment):
            raise HTTPException(status_code=422, detail="答えの階が、この案件の階にありません")
        existing = (await db.execute(select(Member).where(
            Member.floor_id.in_([f.id for f in floors.values()]), Member.is_deleted.is_not(True)))).scalars().all()
        record_id = str(__import__("uuid").uuid4())
        made, number = [], 0
        for floor_id in dict.fromkeys(str(entry.floor_id) for entry in body.equipment):
            floor = floors[floor_id]
            elevation = float(floor.elevation or 0.0)
            on_floor = [m for m in existing if str(m.floor_id) == floor_id]
            slabs = [_plan_rect(m) for m in on_floor if m.type == "SLB"]
            area = bounds_of(slabs) or bounds_of(_plan_rect(m) for m in on_floor)
            entries = [entry for entry in body.equipment if str(entry.floor_id) == floor_id]
            blocks = [(entry, i) for entry in entries for i in range(entry.count)]
            # 避ける部材: どの階の部材でも、設備基礎の高さの範囲（床から一番高い設備基礎の天端まで）に重なる物
            top = max(entry.height_m for entry in entries)
            obstacles = []
            for m in existing:
                other = floors.get(str(m.floor_id))
                center = (float(other.elevation or 0.0) if other else 0.0) + float(m.pos_z or 0.0)
                half = float(m.height or 0.0) / 2
                if overlaps_height(center - half, center + half, elevation, elevation + top):
                    obstacles.append(_plan_rect(m))
            centers = place_blocks([(entry.width_m, entry.depth_m) for entry, _i in blocks], obstacles, area)
            for (entry, i), (cx, cy, inside) in zip(blocks, centers):
                number += 1
                size = size_text(entry.width_m, entry.depth_m, entry.height_m)
                name = (entry.name or "").strip() or f"設備基礎 {size}"
                where = "ほかの部材に接しない床の上" if inside else "建物の外（床の上に空きが無い）"
                note = (f"設備基礎の質問の答え（{floor.name}・{size}mm・{entry.count} 個のうち {i + 1}）で作った。"
                        f"位置は図面から読んでいない仮の位置（{where}）。型枠は周長×高さで位置によらない。"
                        "位置と寸法は読取確認で確かめる（見張りの答えで作った）")
                m_in = MemberCreate(
                    type="FND", name=name[:40], width=round(entry.width_m, 4), depth=round(entry.depth_m, 4),
                    height=round(entry.height_m, 4), pos_x=cx, pos_y=cy, pos_z=round(entry.height_m / 2, 4),
                    location_type="EQUIPMENT_FOUNDATION",
                    properties={"input_review": {"basis": "design", "note": note[:MAX_NOTE_LENGTH], "level_datum": "floor",
                                                 "level_value_m": round(entry.height_m, 4), "level_reference": "top",
                                                 "dimensions_checked": False, "position_checked": False}})
                member = await build_created_member(db, floor.id, project_id, m_in, actor_id)
                key = f"{PART}:{number}"
                member.properties = {**(member.properties or {}), WATCH_FILL: {
                    "fix": record_id, "key": key, "part": PART, "question": row["key"], "of": None}}
                made.append((member, {"key": key, "part": PART}))
        db.add_all([member for member, _item in made])
        await db.flush()
        (await db.execute(select(Member).where(Member.id.in_([member.id for member, _item in made]))
                          .execution_options(populate_existing=True))).scalars().all()
        created = [{"id": str(member.id), "name": member.name, "floor_id": str(member.floor_id), "part": item["part"],
                    "key": item["key"], "snapshot": _created_snapshot(member)} for member, item in made]
        record = new_record(row, [], actor_id, datetime.now(timezone.utc), created=created, record_id=record_id)
        # 何を答えたかを記録の内訳の先頭に残す（取り消しの画面で分かるように）
        answered = [f"{floors[str(e.floor_id)].name} {size_text(e.width_m, e.depth_m, e.height_m)} × {e.count} 個"
                    for e in body.equipment]
        record["details"] = (answered + list(record.get("details") or []))[:20]
        extra = await _remember(db, project_id, actor_id, lambda settings: with_record(settings, record),
                                {"added": record["id"], "key": record["key"], "created": len(created)})
        await log_operations(db, extra + [build_entry(
            user_id=actor_id, project_id=project_id, action_type="INSERT", target_table="members",
            target_id=member.id, target_name=member.name, old_value=None, new_value=member_snapshot(member),
        ) for member, _item in made])
        return record, {member.id for member, _item in made}

    await db.rollback()
    try:
        async with _project_write_lock(project_id):
            record, ids = await _run_member_write(db, work)
    except _Changed as changed:
        return _changed(changed.message)
    schedule_geometry_refresh(background_tasks, project_id, ids)
    result = await run_watches(db, await _project(db, project_id, org_id))
    result["fixed"] = {"id": record["id"], "count": len(record["created"]),
                       "floor_ids": sorted({entry["floor_id"] for entry in record["created"]})}
    return result

async def _create_section_walls_fix(db: AsyncSession, background_tasks: BackgroundTasks, project_id: UUID, org_id: UUID,
                                    actor_id: UUID, body: WatchFixBody):
    """伏図の頁の断面の図の質問の答えで腰壁・立上りを作る（決定 16・2026-11-24）。全部か無か・取り消しは床の候補と同じ道。

    別の図面で数えた階・長さ・高さ・厚さを受けて、両面の型枠の壁（型 HRW）を作る。位置は図面から読んでいないので、
    ほかの部材に接しない所に仮に置く（設備基礎と同じ部品）。下端は階の床。作った壁は未確認・印 watch_fill つき"""
    from src.api.members import MemberCreate, _project_write_lock, _run_member_write, build_created_member
    from src.db.models import Floor
    from src.services.operation_log_service import member_snapshot
    from src.services.member_geometry_refresh import schedule_geometry_refresh
    from src.services.watches.equipment_fix import bounds_of, overlaps_height, place_blocks
    from src.services.watches.floor_fill import WATCH_FILL
    from src.services.watches.section_walls_fix import (
        MAX_WALLS, PART, WALL_TYPE, wall_name, wall_note, wall_size_text,
    )

    if not body.walls:
        raise HTTPException(status_code=422, detail="腰壁・立上りの階・長さ・高さ・厚さを入れてください")
    if body.skip or body.thickness_m is not None or body.value_m is not None or body.equipment:
        raise HTTPException(status_code=422, detail="この質問は腰壁・立上りの寸法だけを入れて直します")
    if len(body.walls) > MAX_WALLS:
        raise HTTPException(status_code=422, detail=f"1 回に作れる壁は {MAX_WALLS} 枚までです")
    # 読取確認と式Aは平面の長辺を長さとする。入力の逆転は保存時の丸めで隠さず、全行を作成前に確認する。
    for number, entry in enumerate(body.walls, start=1):
        if entry.length_m < entry.thickness_m:
            raise HTTPException(
                status_code=422,
                detail=f"{number} 行目の長さが厚さより短くなっています。長さと厚さの入力欄と単位を確認してください。",
            )

    async def work():
        project = await _project_for_update(db, project_id)
        row = {item["key"]: item for item in (await run_watches(db, project))["suspicions"]}.get(body.key)
        if row is None:
            raise _Changed(GONE_MESSAGE)
        if row["fingerprint"] != body.fingerprint:
            raise _Changed()
        if body.answer_fingerprint is not None:
            if body.answer_fingerprint != row.get("answer_fingerprint"):
                raise _Changed()
        elif row.get("state") == "stale":
            raise _Changed()
        if row.get("resolved"):
            raise _Changed("この断面はすでに回答済みです。回答を見直してから壁を追加してください")
        if not (row.get("fix") or {}).get("walls"):
            raise HTTPException(status_code=422, detail="この疑いは腰壁・立上りの寸法を入れて直せません")
        floors = {str(f.id): f for f in (await db.execute(select(Floor).where(Floor.project_id == project_id))).scalars()}
        if any(str(entry.floor_id) not in floors for entry in body.walls):
            raise HTTPException(status_code=422, detail="答えの階が、この案件の階にありません")
        existing = (await db.execute(select(Member).where(
            Member.floor_id.in_([f.id for f in floors.values()]), Member.is_deleted.is_not(True)))).scalars().all()
        record_id = str(__import__("uuid").uuid4())
        made, number = [], 0
        for floor_id in dict.fromkeys(str(entry.floor_id) for entry in body.walls):
            floor = floors[floor_id]
            elevation = float(floor.elevation or 0.0)
            on_floor = [m for m in existing if str(m.floor_id) == floor_id]
            slabs = [_plan_rect(m) for m in on_floor if m.type == "SLB"]
            area = bounds_of(slabs) or bounds_of(_plan_rect(m) for m in on_floor)
            entries = [entry for entry in body.walls if str(entry.floor_id) == floor_id]
            # 避ける部材: どの階の部材でも、壁の高さの範囲（床から一番高い壁の天端まで）に重なる物
            top = max(entry.height_m for entry in entries)
            obstacles = []
            for m in existing:
                other = floors.get(str(m.floor_id))
                center = (float(other.elevation or 0.0) if other else 0.0) + float(m.pos_z or 0.0)
                half = float(m.height or 0.0) / 2
                if overlaps_height(center - half, center + half, elevation, elevation + top):
                    obstacles.append(_plan_rect(m))
            centers = place_blocks([(entry.length_m, entry.thickness_m) for entry in entries], obstacles, area)
            for entry, (cx, cy, inside) in zip(entries, centers):
                number += 1
                size = wall_size_text(entry.length_m, entry.height_m, entry.thickness_m)
                where = "ほかの部材に接しない床の上" if inside else "建物の外（床の上に空きが無い）"
                height = round(entry.height_m, 4)
                m_in = MemberCreate(
                    type=WALL_TYPE, name=wall_name(entry.name, entry.length_m, entry.height_m, entry.thickness_m),
                    width=round(entry.length_m, 4), depth=round(entry.thickness_m, 4), height=height,
                    pos_x=cx, pos_y=cy, pos_z=height / 2, side_class=entry.side_class,
                    properties={"input_review": {"basis": "design",
                                                 "note": wall_note(floor.name, size, where)[:MAX_NOTE_LENGTH],
                                                 "level_datum": "floor", "level_value_m": height,
                                                 "level_reference": "top",
                                                 "dimensions_checked": False, "position_checked": False}})
                member = await build_created_member(db, floor.id, project_id, m_in, actor_id)
                key = f"{PART}:{number}"
                member.properties = {**(member.properties or {}), WATCH_FILL: {
                    "fix": record_id, "key": key, "part": PART, "question": row["key"], "of": None}}
                made.append((member, {"key": key, "part": PART}))
        db.add_all([member for member, _item in made])
        await db.flush()
        (await db.execute(select(Member).where(Member.id.in_([member.id for member, _item in made]))
                          .execution_options(populate_existing=True))).scalars().all()
        created = [{"id": str(member.id), "name": member.name, "floor_id": str(member.floor_id), "part": item["part"],
                    "key": item["key"], "snapshot": _created_snapshot(member)} for member, item in made]
        record = new_record(row, [], actor_id, datetime.now(timezone.utc), created=created, record_id=record_id)
        # 何を答えたかを記録の内訳の先頭に残す（取り消しの画面で分かるように）
        answered = [f"{floors[str(e.floor_id)].name} {wall_name(e.name, e.length_m, e.height_m, e.thickness_m)}"
                    f"（{wall_size_text(e.length_m, e.height_m, e.thickness_m)}）" for e in body.walls]
        record["details"] = (answered + list(record.get("details") or []))[:20]
        extra = await _remember(db, project_id, actor_id, lambda settings: with_record(settings, record),
                                {"added": record["id"], "key": record["key"], "created": len(created)})
        await log_operations(db, extra + [build_entry(
            user_id=actor_id, project_id=project_id, action_type="INSERT", target_table="members",
            target_id=member.id, target_name=member.name, old_value=None, new_value=member_snapshot(member),
        ) for member, _item in made])
        return record, {member.id for member, _item in made}

    await db.rollback()
    try:
        async with _project_write_lock(project_id):
            record, ids = await _run_member_write(db, work)
    except _Changed as changed:
        return _changed(changed.message)
    schedule_geometry_refresh(background_tasks, project_id, ids)
    result = await run_watches(db, await _project(db, project_id, org_id))
    result["fixed"] = {"id": record["id"], "count": len(record["created"]),
                       "floor_ids": sorted({entry["floor_id"] for entry in record["created"]})}
    return result

MAX_NOTE_LENGTH = 1000
_CREATED_FIELDS = ("type", "name", "width", "depth", "height", "pos_x", "pos_y", "pos_z", "is_locked")
# 人が変えられる、ほかの列（確認の印・区分・底の扱い・注記と答えの記録・図面の出どころ）。値が大きいので指紋で残す。
# 裏の処理が書く列（要確認の印と理由・数量・形）は入れない（再計算だけで取り消せなくならないように）
_CREATED_DIGEST_FIELDS = ("formwork_type", "location_type", "is_confirmed", "properties", "bottom_face_policy",
                          "side_class", "bottom_class", "source_drawing_id", "source_page", "source_bbox")


def _created_snapshot(member) -> dict:
    """作った部材の値（取り消しの前に、人が変えていないか・確かめていないかを比べる）"""
    from src.services.operation_log_service import member_snapshot

    values = {key: (round(float(getattr(member, key)), 4) if isinstance(getattr(member, key), float) else getattr(member, key))
              for key in _CREATED_FIELDS}
    rest = json.dumps(member_snapshot(member, _CREATED_DIGEST_FIELDS), sort_keys=True, ensure_ascii=False, default=str)
    values["rest"] = hashlib.sha256(rest.encode("utf-8")).hexdigest()[:16]
    return values


async def _undo_created(db: AsyncSession, project_id: UUID, org_id: UUID, actor_id: UUID, record: dict):
    """作った部材を消す取り消し（全部か無か）。人が変えた・確かめた部材、もう無い部材があれば、何も消さずに断る"""
    from src.api.members import _project_write_lock, _run_member_write
    from src.services.operation_log_service import member_snapshot

    async def work():
        await _project_for_update(db, project_id)
        ids = [UUID(entry["id"]) for entry in record.get("created") or []]
        members = {str(m.id): m for m in (await db.execute(select(Member).where(Member.id.in_(ids))
                                                             .execution_options(populate_existing=True))).scalars()}
        for entry in record.get("created") or []:
            member = members.get(entry["id"])
            if member is None or member.is_deleted or member.is_locked or _created_snapshot(member) != entry.get("snapshot"):
                raise _Changed()
        entries = []
        for member in members.values():
            entries.append(build_entry(user_id=actor_id, project_id=project_id, action_type="DELETE", target_table="members",
                                       target_id=member.id, target_name=member.name, old_value=member_snapshot(member),
                                       new_value=None))
            await db.delete(member)
        await db.flush()
        extra = await _remember(db, project_id, actor_id, lambda settings: with_undone(settings, record["id"], actor_id),
                                {"undone": record["id"], "key": record.get("key"), "deleted": len(entries)})
        await log_operations(db, extra + entries)
        return len(entries)

    await db.rollback()
    try:
        async with _project_write_lock(project_id):
            count = await _run_member_write(db, work)
    except _Changed:
        return _changed("作った後に部材が変わった・確かめられた・消されたため、取り消せません。読取確認で直すか消してください")
    result = await run_watches(db, await _project(db, project_id, org_id))
    result["undone"] = {"id": record["id"], "count": count,
                        "floor_ids": sorted({entry["floor_id"] for entry in record.get("created") or []})}
    return result


@router.post("/projects/{project_id}/watch/fixes/{fix_id}/undo")
async def undo_watch_fix(
    project_id: UUID,
    fix_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """直した記録から取り消す。直す前の値に戻す（直した後に部材が変わっていたら、何も変えずに 409）"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="部材を直す権限がありません")
    from src.api.members import MemberChangeConflict, MemberChanges, MemberPatchRequest, _save_member_patches

    actor_id = current_user.id
    project = await _project(db, project_id, org_id)
    record = next((entry for entry in saved_fixes(project.settings) if entry.get("id") == fix_id[:64]), None)
    if record is None:
        raise HTTPException(status_code=404, detail="直した記録が見つかりません")
    if record.get("undone_at"):
        return _changed("この直しは、もう取り消してあります")
    if record.get("created"):
        return await _undo_created(db, project_id, org_id, actor_id, record)
    items = []
    for entry in record.get("members") or []:
        changes: dict[str, Any] = {"properties": {"input_review": entry.get("before")}}
        expected: dict[str, Any] = {"properties": {"input_review": entry.get("after")}}
        if entry.get("before_height") is not None and entry.get("after_height") is not None:
            # せいを直した記録（梁のせいの和の書き方）は、せいも戻す
            changes["height"] = entry["before_height"]
            expected["height"] = entry["after_height"]
        if entry.get("before_dims") and entry.get("after_dims"):
            # 縦横を直した記録（独立基礎の縦横と伏図の寸法線）は、縦横も戻す
            changes.update(entry["before_dims"])
            expected.update(entry["after_dims"])
        if entry.get("before_location") and entry.get("after_location"):
            # 部位区分を変えた記録（高さの無い柱の下の基礎柱を基礎部の行に）は、区分も戻す
            changes["location_type"] = entry["before_location"]
            expected["location_type"] = entry["after_location"]
        if entry.get("before_z") and entry.get("after_z"):
            # 直す前に採用の高さの記録が無かった部材は、input_review を外しても中心の高さが戻らないので、高さも戻す
            changes.update(entry["before_z"])
            expected.update(entry["after_z"])
        items.append((UUID(entry["id"]), MemberPatchRequest(changes=MemberChanges(**changes), expected=expected), None))
    summary = {"undone": record["id"], "key": record.get("key"), "members": len(items)}

    async def remember(_applied) -> list[dict]:
        # 確認の印は戻さない（製品の決まり: 値を元に戻しただけでは、古い確認の証明を戻さない。読取確認で確かめ直す）
        return await _remember(db, project_id, actor_id, lambda settings: with_undone(settings, record["id"], actor_id),
                               summary)

    try:
        _responses, updated = await _save_member_patches(
            db, background_tasks, project_id=project_id, org_id=org_id, actor_id=actor_id, items=items,
            before_commit=remember)
    except MemberChangeConflict:
        return _changed("直した後に部材の高さが変わったため、取り消せません。読取確認で高さを直してください")
    except HTTPException as exc:
        if exc.status_code == 404:
            return _changed("直した部材の一部が消されたため、取り消せません。読取確認で高さを直してください")
        raise
    if updated == 0:
        # 部材はもう直す前の値（人が戻した）。記録だけ取り消し済みにする（部材の変更が無いので、ここで確定する）
        await log_operations(db, await _remember(
            db, project_id, actor_id, lambda settings: with_undone(settings, record["id"], actor_id), summary))
    result = await run_watches(db, await _project(db, project_id, org_id))
    result["undone"] = {"id": record["id"], "count": updated,
                        "floor_ids": sorted({str(entry["floor_id"]) for entry in record.get("members") or []
                                             if entry.get("floor_id")})}
    return result
