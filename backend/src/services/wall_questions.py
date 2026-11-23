"""壁の質問の一覧（C4・2026-11-21・優先表「質問の流れの骨組み」の「壁の答えを画面から答えられるようにする」）。

画面が壁の区間ごとに答え（`PUT /api/projects/{id}/wall-answers`）を入れられるよう、聞く区間を 1 つの表にして返す。
読むだけ（DB にも案件の設定にも書かない。計算もしない）。

1 行は区間（階・壁の通り・両端の通り。鍵は `wall_answers.answer_key`）。行の出どころは 3 つで、どれか 1 つにあれば行にする:
- ``band``: 今の図面の記録の伏図の壁の帯（`wall_answer_sync.section_index`。答えから壁を作るのと同じ区間）
- ``elevation``: 今の図面の記録の軸組図の読み（`elevation_walls.wall_answer_drafts` の区間）
- ``answer``: 保存した人の答え（今の図面に区間が無くても行にする＝取り込み直しで区間が変わっても答えを見せる）

決め:
- **推奨の答え**は軸組図の下書き（`wall_answer_drafts`。物差しは `wall_answer_sync.bay_faces`）だけ。読取の候補（未確認）
  で、人が受けるまで答えにも計算にも入れない（AI 候補・人の確認・式の結果を区別する決まり）。下書きにならない区間は、
  その理由（``recommended_ask``）を返す（黙って空にしない）。
- 軸組図の階の名前（``2FL``・``RFL``）は、案件の階の名前と `watches.drawing_set.floor_key` で突き合わせる。当たる階が
  無い・2 つ以上ある時は推測で当てずに、行にしないで ``unmapped_floors`` に階の名前・理由・区間の数を残す。
- 区間の今の状態（``state``）は、保存した答えのまま答えから壁を作る段取り（`plan_answered_walls`。計算の前に流れる物と
  同じ）で決める: ``unanswered``（答えが無い）・``will_build``（次の計算で作る・直す）・``built``（作った壁がそのまま）・
  ``ask``（答えから作れない。理由つき）・``covered``（既にある壁が覆うので作らない）・``unmatched``（今の図面に区間が
  無い）・``stale``（作った図面の読み直し待ちで据え置き）・``held``（作った壁を人が直した・鍵を掛けた・消した）。
"""
from __future__ import annotations

import collections
from typing import Any, Iterable, Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.db.models import Floor, Member
from src.services.calculation_constants import SMALL_OPENING_THRESHOLD, resolve_small_opening_threshold
from src.services.elevation_walls import page_read, wall_answer_drafts
from src.services.wall_answer_sync import MARK, bay_faces, mark_of, plan_answered_walls, section_index
from src.services.wall_answers import SEP, answer_key, saved_answers
from src.services.watches.drawing_set import floor_key

ANSWER_FIELDS = ("kind", "koshi_mm", "tare_mm", "koshi_from", "thickness_mm", "length_mm", "range_from", "offset_mm",
                 "reason", "by", "at")
DRAFT_FIELDS = ("kind", "koshi_mm", "tare_mm", "koshi_from", "length_mm", "range_from", "offset_mm")
STATES = ("unanswered", "will_build", "built", "ask", "covered", "unmatched", "stale", "held")
# 下書きの物差しが取れなかった符号（bay_faces）の利用者の言葉。無い符号は答えから壁を作る段取りの理由の符号のまま
FACE_REASONS = {
    "unmatched": "伏図の壁の帯にこの区間が無い（柱の面・上の部材の下端を測れない）",
    "many_pages": "同じ区間が 2 頁以上の伏図の帯で引ける",
    "no_band": "伏図の壁の帯にこの区間が無い（柱の面・上の部材の下端を測れない）",
    "short_band": "伏図の壁の帯が区間の一部しか覆わない（柱の面・上の部材の下端を測れない）",
}


def _elevation_records(records: Mapping[str, Mapping[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
    """今の図面の記録から、今の読みの版で読めた軸組図の頁 {(図面の id, 頁): 記録}"""
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for drawing_id in sorted(records):
        for page_text, entry in ((records[drawing_id] or {}).get("pages") or {}).items():
            elevation = entry.get("elevation_walls") if isinstance(entry, Mapping) else None
            if not page_read(elevation):
                continue
            try:
                out[(str(drawing_id), int(page_text))] = elevation
            except (TypeError, ValueError):
                continue
    return out


def _floor_map(floors: Iterable[Mapping[str, Any]], names: Iterable[str]) -> tuple[dict[str, str], dict[str, str]]:
    """軸組図の階の名前 → 案件の階の id。当たらない名前は {名前: 理由の符号（no_floor・many_floors）}"""
    by_key: dict[str, list[str]] = collections.defaultdict(list)
    for floor in floors:
        by_key[floor_key(floor["name"])].append(str(floor["id"]))
    mapped, missing = {}, {}
    for name in sorted(set(names)):
        ids = by_key.get(floor_key(name)) or []
        if len(ids) == 1:
            mapped[name] = ids[0]
        else:
            missing[name] = "no_floor" if not ids else "many_floors"
    return mapped, missing


def _states(plan: Mapping[str, Any], members: list[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """答えから壁を作る段取りから、鍵ごとの状態 {state, code, reason}"""
    key_of = {str(m["id"]): str((mark_of(m) or {}).get("key")) for m in members if mark_of(m)}
    out: dict[str, dict[str, Any]] = {}
    for item in plan["create"] + plan["update"]:
        out[item["key"]] = {"state": "will_build"}
    for member_id in plan["keep"]:
        if member_id in key_of:
            out[key_of[member_id]] = {"state": "built"}
    for item in plan["asks"]:
        out[item["key"]] = {"state": "ask", "code": item.get("code"), "reason": item.get("reason")}
    for item in plan["covered"]:
        out[item["key"]] = {"state": "covered", "code": item.get("code"),
                            "reason": "既にある壁がこの答えの形を覆うので、答えから壁を作らない（二重に数えない）"}
    for key in plan["unmatched"]:
        out[key] = {"state": "unmatched", "reason": "今の図面にこの区間が無い（答えは残している）"}
    for item in plan["stale"]:
        out[item["key"]] = {"state": "stale", "reason": "作った図面の読み直し待ち（作った壁は据え置き）"}
    for item in plan["held"]:
        out[item["key"]] = {"state": "held", "code": item.get("why"),
                            "reason": "答えから作った壁を人が直した・鍵を掛けた・消したので、答えから作り直さない"}
    return out


def question_rows(*, floors: list[Mapping[str, Any]], answers: Mapping[str, Mapping[str, Any]],
                  members: list[Mapping[str, Any]], shifts: Mapping[str, float] | None,
                  records: Mapping[str, Mapping[str, Any]], frames: Mapping[str, Mapping[int, Mapping[str, Any]]],
                  pending_drawings: Iterable[str] | None = None,
                  opening_threshold: float = SMALL_OPENING_THRESHOLD) -> dict[str, Any]:
    """壁の質問の表を作る（DB に触れない。材料の形は `plan_answered_walls` と同じ。floors は {id, name, elevation}。
    opening_threshold は案件の開口の下限〈m²〉で、答えから作る時と同じ値を渡す）"""
    elevations = {str(f["id"]): float(f["elevation"]) for f in floors}
    floor_names = {str(f["id"]): str(f["name"]) for f in floors}
    pending = list(pending_drawings or ())

    index, _pages = section_index(records, frames, elevations)
    elevation_records = _elevation_records(records)
    listed = wall_answer_drafts(elevation_records, {})                 # 区間の一覧（物差しなし）
    floor_of, missing = _floor_map(floors, (r["floor"] for r in listed))
    name_of = {floor_id: name for name, floor_id in floor_of.items()}
    unmapped = collections.Counter(r["floor"] for r in listed if r["floor"] not in floor_of)

    elevation_keys = {answer_key(floor_of[r["floor"]], r["line"], r["start"], r["end"])
                      for r in listed if r["floor"] in floor_of}
    faces, face_asks = bay_faces(sorted(elevation_keys), elevations=elevations, members=members, shifts=shifts,
                                 records=records, frames=frames)

    def by_name(key: str) -> tuple[str, str, str, str]:
        floor_id, line, first, second = key.split(SEP)
        return (name_of[floor_id], line, first, second)

    drafts = {}
    for row in wall_answer_drafts(elevation_records, {by_name(k): v for k, v in faces.items()}):
        if row["floor"] in floor_of:
            drafts[answer_key(floor_of[row["floor"]], row["line"], row["start"], row["end"])] = row

    plan = plan_answered_walls(answers=answers, elevations=elevations, members=members, shifts=shifts,
                               records=records, frames=frames, pending_drawings=pending,
                               opening_threshold=opening_threshold)
    states = _states(plan, members)

    rows = []
    for key in set(index) | set(drafts) | set(answers):
        floor_id, line, first, second = key.split(SEP)
        sources = [name for name, where in (("band", index), ("elevation", drafts), ("answer", answers)) if key in where]
        answer = answers.get(key)
        draft_row = drafts.get(key)
        recommended = ({k: v for k, v in draft_row["draft"].items() if k in DRAFT_FIELDS}
                       if draft_row and draft_row["draft"] else None)
        recommended_ask = None
        if draft_row and draft_row["ask"]:
            recommended_ask = dict(draft_row["ask"])
            if recommended_ask.get("code") == "no_faces" and key in face_asks:
                code = face_asks[key]
                recommended_ask = {"code": f"no_faces:{code}",
                                   "reason": FACE_REASONS.get(code, recommended_ask["reason"] + f"（{code}）")}
        answered = {k: answer.get(k) for k in ANSWER_FIELDS if answer.get(k) is not None} if answer else None
        state = states.get(key) or ({"state": "unanswered"} if answer is None
                                    else {"state": "unmatched", "reason": "今の図面にこの区間が無い（答えは残している）"})
        rows.append({
            "key": key, "floor_id": floor_id, "floor_name": floor_names.get(floor_id), "line": line,
            "start": first, "end": second, "sources": sources, "answer": answered,
            "recommended": recommended,
            "recommended_from": ({"drawing_id": draft_row["page"][0], "pages": [p[1] for p in draft_row["pages"]]}
                                 if draft_row else None),
            "recommended_ask": recommended_ask,
            # 人の答えと推奨が違う（人の答えを優先する。画面が見比べられるように印だけ付ける）
            "differs": bool(answered and recommended
                            and {k: answered.get(k) for k in DRAFT_FIELDS} != {k: recommended.get(k) for k in DRAFT_FIELDS}),
            **{"state": state["state"], "state_code": state.get("code"), "state_reason": state.get("reason")},
        })
    rows.sort(key=lambda r: (elevations.get(r["floor_id"], float("inf")), r["floor_name"] or "", r["line"],
                             r["start"], r["end"]))
    counts = collections.Counter(r["state"] for r in rows)
    return {
        "rows": rows,
        "summary": {
            "rows": len(rows), "answered": sum(1 for r in rows if r["answer"]),
            "recommended": sum(1 for r in rows if r["recommended"]),
            "differs": sum(1 for r in rows if r["differs"]),
            "by_state": {state: counts.get(state, 0) for state in STATES},
            "elevation_pages": len(elevation_records), "pending_drawings": len(pending),
        },
        # 軸組図の階の名前が案件の階に当たらず、行にしなかった区間（黙って捨てない）
        "unmapped_floors": [{"name": name, "why": missing[name], "sections": unmapped[name]} for name in sorted(missing)],
    }


async def wall_questions(db: AsyncSession, project_id: UUID, settings: Mapping[str, Any] | None) -> dict[str, Any]:
    """案件の壁の質問の表（読むだけ・鍵を取らない）"""
    from src.services.wall_answer_apply import load_drawing_inputs, member_row

    floors = [{"id": str(f.id), "name": f.name, "elevation": float(f.elevation)} for f in (await db.execute(
        select(Floor.id, Floor.name, Floor.elevation).where(Floor.project_id == project_id))).all()]
    members = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id).where(Floor.project_id == project_id)
        .options(selectinload(Member.openings)))).scalars().all()
    rows = [member_row(m, isinstance(m.properties, dict) and MARK in m.properties) for m in members]
    records, frames, shifts, pending = await load_drawing_inputs(db, project_id, dict(settings or {}))
    return question_rows(floors=floors, answers=saved_answers(settings), members=rows, shifts=shifts,
                         records=records, frames=frames, pending_drawings=pending,
                         opening_threshold=resolve_small_opening_threshold(settings))
