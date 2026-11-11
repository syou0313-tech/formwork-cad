"""型枠の区分（面ごと）の一覧と決まりの API（2026-11-11・計画の追記 2 の確認 3）

    GET /api/projects/{project_id}/face-classes
        区分の一覧（最初からある 2 つ＋足した区分）・よく使う区分の候補・決まり・
        決まりを作るための材料（階・通り芯の名前・部材の種類）・断面リストの備考から出した候補
    GET /api/projects/{project_id}/face-classes/members
        部材ごとの、面ごとの区分（どこから決まったか）と、採用済みの面積の分け方
    PUT /api/projects/{project_id}/face-classes
        足した区分の一覧と決まりを、まとめて置き換える

区分の一覧と決まりは案件の設定（projects.settings の formwork_classes・face_class_rules）に持つが、
案件の設定の更新（PUT /api/projects/{id}）からは書けない。画面のあちこちが設定の全体を送り返すので、
古い写しで一覧や決まりが黙って戻るのを防ぐため、書く入口をここ 1 つにしている。

区分と決まりは面積を変えない（採用済みの面積を、内訳のどの行へ入れるかだけを決める）。
要再計算の印は付けず、誰が・いつ・何から何へ変えたかを操作の記録に残す。
"""
import hashlib
import json
import logging
import unicodedata
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from src.api.deps import get_current_org_id, get_current_user, get_db, require_project_editable
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Project, User
from src.services.face_classes import (
    BUILTIN_CLASSES, PRESET_CLASSES, SETTING_CLASSES, SETTING_RULES, FaceClassError, FaceClassResolver,
    class_catalog, load_grids, saved_rules, validate_class_list, validate_rules,
)
from src.services.member_schedule_service import normalize_symbol
from src.services.operation_log_service import build_entry, log_operations

logger = logging.getLogger(__name__)

router = APIRouter()

ACTION_SETTINGS_UPDATE = "SETTINGS_UPDATE"

# 断面リストの備考から区分の候補を出す言葉（上から順に見て、最初に当たったもの）。
# 候補は示すだけで、人が採用して初めて決まりになる（どの範囲がその区分かは、範囲図を見て人が決める）
_REMARK_HINTS: tuple[tuple[str, str, str], ...] = (
    ("フェローデッキ", "FERRO_DECK", "bottom"),
    ("フラットデッキ", "FLAT_DECK", "bottom"),
    ("デッキ", "FLAT_DECK", "bottom"),
    ("断熱", "INSULATION_FORM", "bottom"),
    ("化粧打放", "DECORATIVE", "side"),
    ("化粧打ち放", "DECORATIVE", "side"),
    ("打放", "EXPOSED", "side"),
    ("打ち放", "EXPOSED", "side"),
)


class FaceClassesBody(BaseModel):
    """足した区分の一覧と決まり（まとめて置き換える）"""
    model_config = ConfigDict(extra="forbid")

    classes: list[dict]
    rules: list[dict]
    # 読んだ時点の版（GET の revision）。送られていて、今の版と違えば断る（ほかの画面の保存を黙って消さない）
    expected_revision: str | None = None


CODE_CHANGED_ELSEWHERE = "FACE_CLASSES_CHANGED"


def _revision(settings: dict | None) -> str:
    """保存されている区分の一覧と決まりの版（中身から作る。変われば必ず変わる）"""
    source = settings or {}
    body = json.dumps({"classes": source.get(SETTING_CLASSES) or [], "rules": source.get(SETTING_RULES) or []},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


async def _project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """他組織の案件は 404（存在を漏らさない。ほかの API と同じ扱い）"""
    project = (await db.execute(
        select(Project).where(Project.id == project_id).where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


async def _member_class_usage(db: AsyncSession, project_id: UUID) -> dict[str, dict[str, int]]:
    """部材の指定が使っている区分（コード → {side: 件数, bottom: 件数, trashed: 外した部材の件数}）。

    外した（復元できる）部材は side・bottom に数えず、trashed に数える。一覧から消してよいかは 3 つとも見る
    （外した部材が使っている区分を消すと、復元した時に一覧に無い区分を指す部材ができる。2026-11-11 レビュー）。
    """
    usage: dict[str, dict[str, int]] = {}
    rows = (await db.execute(text("""
        SELECT m.side_class, m.bottom_class, COALESCE(m.is_deleted, false) AS trashed, count(*) AS n
        FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid
          AND (m.side_class IS NOT NULL OR m.bottom_class IS NOT NULL)
        GROUP BY m.side_class, m.bottom_class, COALESCE(m.is_deleted, false)
    """), {"pid": project_id})).fetchall()
    for row in rows:
        for face, code in (("side", row.side_class), ("bottom", row.bottom_class)):
            if code:
                counts = usage.setdefault(code, {"side": 0, "bottom": 0, "trashed": 0})
                counts["trashed" if row.trashed else face] += int(row.n)
    return usage


async def _remark_suggestions(db: AsyncSession, project_id: UUID, rules: list[dict]) -> list[dict]:
    """断面リストの備考から出した、区分の候補（符号ごと）。同じ区分・同じ面はまとめる。

    既に同じ符号・同じ面の決まりがある符号は出さない。
    """
    rows = (await db.execute(text("""
        SELECT symbol, member_type, remarks FROM member_schedules
        WHERE project_id = :pid AND remarks IS NOT NULL AND remarks <> ''
        ORDER BY member_type, symbol
    """), {"pid": project_id})).fetchall()
    covered = {(rule["face"], normalize_symbol(name)) for rule in rules for name in rule.get("names") or []}
    # 断面リストの符号は大文字・ハイフン抜きにそろえた形で保存されている。決まりは部材の符号と図面どおりの
    # 大文字・小文字で比べるので、候補には、その符号で引き当たる部材の符号（図面どおりの形）を出す。
    # 部材がまだ無い符号は、断面リストの形のまま出す
    written: dict[str, list[str]] = {}
    for name in (await db.execute(text("""
        SELECT DISTINCT m.name FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false AND m.name IS NOT NULL
        ORDER BY 1
    """), {"pid": project_id})).scalars().all():
        written.setdefault(normalize_symbol(name), []).append(name.strip())
    grouped: dict[tuple, dict] = {}
    for row in rows:
        remark = unicodedata.normalize("NFKC", row.remarks)
        for word, code, face in _REMARK_HINTS:
            if word not in remark:
                continue
            if (face, normalize_symbol(row.symbol)) not in covered:
                item = grouped.setdefault((code, face, row.member_type), {
                    "class": code, "face": face, "member_type": row.member_type, "names": [], "remarks": []})
                for name in written.get(normalize_symbol(row.symbol)) or [row.symbol]:
                    if name not in item["names"]:
                        item["names"].append(name)
                if row.remarks not in item["remarks"] and len(item["remarks"]) < 3:
                    item["remarks"].append(row.remarks)
            break
    return list(grouped.values())


async def _payload(db: AsyncSession, project: Project) -> dict:
    settings = project.settings or {}
    catalog = class_catalog(settings)
    rules = saved_rules(settings, catalog)
    usage = await _member_class_usage(db, project.id)
    rule_usage: dict[str, int] = {}
    for rule in rules:
        rule_usage[rule["class"]] = rule_usage.get(rule["class"], 0) + 1
    floors = (await db.execute(
        select(Floor.id, Floor.name, Floor.elevation).where(Floor.project_id == project.id)
        .order_by(Floor.elevation, Floor.name))).all()
    # 通り芯の名前（決まりの範囲の選択肢）。通り芯の表と、取込が部材に残した通り芯の名前の両方から。
    # 並びは座標の順（階で座標が違う時は小さい方）
    grid_positions: dict[str, dict[str, float]] = {"X": {}, "Y": {}}
    grids = await load_grids(db, project.id)
    for floor_grids in grids.values():
        for axis in ("X", "Y"):
            for label, coordinate in (floor_grids.get(axis) or {}).items():
                grid_positions[axis][label] = min(coordinate, grid_positions[axis].get(label, coordinate))
    members = (await db.execute(text("""
        SELECT m.id::text AS id, m.floor_id::text AS floor_id, m.type, m.name, m.pos_x, m.pos_y,
               m.side_class, m.bottom_class, m.formwork_type
        FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
    """), {"pid": project.id})).fetchall()
    types = sorted({row.type for row in members if row.type})
    return {
        # 保存されている一覧と決まりの版。保存の時に送り返すと、ほかの画面が先に保存していた時に断られる
        "revision": _revision(settings),
        "classes": [{**item, "members": usage.get(code, {"side": 0, "bottom": 0, "trashed": 0}),
                     "rules": rule_usage.get(code, 0)}
                    for code, item in catalog.items()],
        "presets": [item for item in PRESET_CLASSES if item["code"] not in catalog],
        "rules": rules,
        # 決まりごとの効き方（この決まりで区分が決まる部材の数・通り芯の範囲を判定できなかった部材の数）。
        # 保存してある決まりについての数字（画面で編集中の決まりの数字ではない）
        "rule_effects": FaceClassResolver(settings, grids).rule_effects(members),
        "floors": [{"id": str(row.id), "name": row.name, "elevation": row.elevation} for row in floors],
        "grid_labels": {axis: [label for label, _ in sorted(grid_positions[axis].items(), key=lambda item: (item[1], item[0]))]
                        for axis in ("X", "Y")},
        "member_types": list(types),
        "suggestions": await _remark_suggestions(db, project.id, rules),
        # 候補が指す区分のうち、まだ一覧に無いもの（採用の時に一緒に足す）
        "preset_by_code": {item["code"]: item for item in (*BUILTIN_CLASSES, *PRESET_CLASSES)},
    }


@router.get("/projects/{project_id}/face-classes")
async def get_face_classes(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """区分の一覧・決まり・決まりを作る材料・断面リストの備考から出した候補（読むだけ）"""
    return await _payload(db, await _project(db, project_id, org_id))


@router.get("/projects/{project_id}/face-classes/members")
async def get_face_class_members(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """部材ごとの、面ごとの区分（どこから決まったか）と、採用済みの面積の分け方（読むだけ）

    内訳の行と同じ分け方。どの部材のどの面が、どの区分に、いくつ入ったかを追える。
    """
    from src.services.quantity_read_service import QuantityReadService

    await _project(db, project_id, org_id)
    return await QuantityReadService.read_face_parts(db, project_id)


@router.put("/projects/{project_id}/face-classes")
async def put_face_classes(
    project_id: UUID,
    body: FaceClassesBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """足した区分の一覧と決まりをまとめて置き換える。

    使われている区分（部材の指定・決まり）は一覧から消せない。面積は変わらないので要再計算の印は付けない。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="型枠の区分を変更する権限がありません")
    project = await _project(db, project_id, org_id)
    before = dict(project.settings or {})
    if body.expected_revision is not None and body.expected_revision != _revision(before):
        # HTTPException は本文を文字列にするので、見分けられる符号つきで直接返す（承認済みの 409 と区別する）
        return JSONResponse(status_code=409, content={"error": {
            "code": CODE_CHANGED_ELSEWHERE,
            "message": "ほかの画面で、この案件の型枠の区分・決まりが変更されています。読み直してから、もう一度変更してください",
            "details": {"revision": _revision(before)},
        }})
    floor_ids = [str(item) for item in (await db.execute(
        select(Floor.id).where(Floor.project_id == project_id))).scalars().all()]
    try:
        classes = validate_class_list(body.classes)
        catalog = class_catalog({SETTING_CLASSES: classes})
        rules = validate_rules(body.rules, catalog, floor_ids)
    except FaceClassError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    usage = await _member_class_usage(db, project_id)
    in_use = sorted(code for code in usage if code not in catalog)
    if in_use:
        names = "・".join(class_catalog(before).get(code, {"name": code})["name"] for code in in_use)
        only_trashed = all(not usage[code]["side"] and not usage[code]["bottom"] for code in in_use)
        raise HTTPException(status_code=422, detail=(
            f"部材が使っている区分は一覧から消せません（{names}）。" + (
                "外した部材（復元できる部材）が使っています。部材を復元して区分の指定を外してから、消してください"
                if only_trashed else "先に、その区分を指定している部材の指定を外してください")))

    merged = dict(before)
    for key, value in ((SETTING_CLASSES, classes), (SETTING_RULES, rules)):
        if value:
            merged[key] = value
        else:
            merged.pop(key, None)
    changed = {key: (before.get(key), merged.get(key)) for key in (SETTING_CLASSES, SETTING_RULES)
               if before.get(key) != merged.get(key)}
    if changed:
        project.settings = merged
        flag_modified(project, "settings")
        await db.flush()
        # 記録と設定の変更を同じ取引で確定する（記録に失敗したら変更ごと巻き戻る）。
        # 対象の表は projects なので、要再計算の印は立たない（面積は変わらない）
        await log_operations(db, [build_entry(
            user_id=current_user.id, project_id=project_id, action_type=ACTION_SETTINGS_UPDATE,
            target_table="projects", target_id=project_id, target_name=project.name,
            old_value={key: value[0] for key, value in changed.items()},
            new_value={key: value[1] for key, value in changed.items()},
        )])
    return await _payload(db, await _project(db, project_id, org_id))
