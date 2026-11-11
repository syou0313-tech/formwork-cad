"""取込んだ頁の部材の位置を、ほかの階と通り芯が重なるようにそろえる（平行移動・2026-11-11）。

取込は、頁ごとに「位置の基準の柱」を原点 (0, 0) にして部材を置く（CoordinateResolverService）。
階によって建物の大きさが違うと、基準の柱が別の通り芯の上になり、階ごとに原点がずれる。
実務の構造図（4 階建て）では、基礎〜2 階は XA1 が 0、3 階〜屋上は XA2 が 0 になり、上の階が 1 スパン
（8.4m）ずれて登録されていた（階をまたぐ接続の判定と、立体の表示が合わない）。

部材には、読んだ通り芯の名前と、そこから決めた位置が残っている（grid_positions）。同じ名前の通り芯が
ほかの階と同じ位置になるように、この頁から読んだ部材をまとめて平行移動する。

- 動かすのは、この取込で作った部材だけ。そのうち、ロック・承認・確認済みでないものだけ
  （人が確認した部材・前からある部材は動かさない）
- この階に前からある部材（置き換えで残した確認済みの部材）が通り芯を 2 本以上持っていれば、それに合わせる
  （階の中で位置が食い違わないことを優先する）。無ければ、ほかの階に合わせる
- ほかの階の基準は、その通り芯を持つ階の過半が同じ位置（2cm 以内）にそろっている通り芯だけを使う。
  階どうしが割れている通り芯（前の版で取込んだ、原点のずれた階が混ざっている案件）は基準にしない
  （中央を取ると、どの階とも重ならない位置へ動かしてしまう）
- 共通の通り芯が 2 本以上あり、ずれの大きさがそろっている（2cm 以内）方向だけ動かす。
  1 本しか無い・間隔が合わない・ほかの階が割れている時は動かさず、知らせる（推測で動かさない）
- 動かした階の「位置の基準の柱」の印は外す（その柱はもう原点に無い）

この階に前からある部材が、通り芯を 2 本以上持っていない時（床板だけ・手で足した部材だけ）は、前からある
部材がどちらの位置にいるかを確かめられない。新しい部材はほかの階に合わせて動かし、前からある部材の数を
返す（呼び出し側が「前からある部材は動かしていません。位置を確かめてください」と知らせる）。
"""
from __future__ import annotations

import statistics
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.queries.spatial_queries import MEMBER_WRITABLE_PREDICATE
from src.services.grid_positions import Grids, grids_from_placements, placement_rows

MIN_COMMON_LINES = 2
CONSISTENT_TOLERANCE_M = 0.02
MOVE_THRESHOLD_M = 0.001
# 動かせなかった理由（方向ごと）。利用者に見せる文は error_codes の W_FLOOR_ORIGIN_UNALIGNED に入れる
STATUS_TEXT = {
    "inconsistent": "通り芯の間隔がほかの階と合わない",
    "inconsistent_same_floor": "通り芯の間隔が、この階に前からある部材と合わない",
    "too_few": "ほかの階と共通の通り芯が 1 本しか無い",
    "others_disagree": "ほかの階どうしで通り芯の位置がそろっていない",
}


def axis_shift(mine: dict[str, float], reference: dict[str, float]) -> dict:
    """1 方向のずれ。{shift, common, spread, status, hint}。status: aligned / move / too_few / inconsistent

    hint: 共通の通り芯が 1 本だけの時の、その 1 本のずれ（動かさないが、ずれがあることを知らせるのに使う）。
    """
    common = sorted(set(mine) & set(reference))
    if len(common) < MIN_COMMON_LINES:
        hint = round(reference[common[0]] - mine[common[0]], 3) if common else None
        return {"shift": 0.0, "common": len(common), "spread": None, "status": "too_few", "hint": hint}
    diffs = [reference[label] - mine[label] for label in common]
    spread = max(diffs) - min(diffs)
    if spread > CONSISTENT_TOLERANCE_M:
        return {"shift": 0.0, "common": len(common), "spread": round(spread, 3), "status": "inconsistent", "hint": None}
    shift = round(statistics.median(diffs), 3)
    status = "move" if abs(shift) >= MOVE_THRESHOLD_M else "aligned"
    return {"shift": shift if status == "move" else 0.0, "common": len(common), "spread": round(spread, 3),
            "status": status, "hint": None}


def agreed_lines(grids: Grids, skip_floor: str | None = None) -> tuple[dict[str, dict[str, float]], dict[str, list[str]]]:
    """ほかの階の通り芯のうち、階どうしで位置がそろっているもの。({方向: {名前: 位置}}, {方向: [割れている名前]})

    その通り芯を持つ階の過半が同じ位置（CONSISTENT_TOLERANCE_M 以内）にある時、その位置を使う。
    1 つの階にしか無い通り芯は、その階の位置を使う。過半が無い（半々に割れている）通り芯は使わない。
    """
    values: dict[tuple[str, str], list[float]] = {}
    for floor_id, axes in grids.items():
        if floor_id == skip_floor:
            continue
        for axis, lines in axes.items():
            for label, coordinate in lines.items():
                values.setdefault((axis, label), []).append(coordinate)
    table: dict[str, dict[str, float]] = {"X": {}, "Y": {}}
    split: dict[str, list[str]] = {"X": [], "Y": []}
    for (axis, label), items in values.items():
        best: list[float] = []
        for candidate in items:
            cluster = [item for item in items if abs(item - candidate) <= CONSISTENT_TOLERANCE_M]
            if len(cluster) > len(best):
                best = cluster
        if len(best) * 2 > len(items):
            table.setdefault(axis, {})[label] = round(statistics.median(best), 6)
        else:
            split.setdefault(axis, []).append(label)
    return table, {axis: sorted(labels) for axis, labels in split.items()}


def plan_shift(rows: list, floor_id: str, new_ids: set[str]) -> dict:
    """この取込で作った部材（new_ids）を、どれだけ動かせばそろうか。DB を読まない純関数"""
    floor_id = str(floor_id)
    new_rows = [row for row in rows if row.id in new_ids]
    mine = grids_from_placements(new_rows)
    # この頁の部材は、取込の最後に下の階へ移っていることがある（伏図の柱・壁の階）。元は同じ頁の座標
    merged: dict[str, dict[str, float]] = {"X": {}, "Y": {}}
    for axes in mine.values():
        for axis, lines in axes.items():
            merged[axis].update(lines)
    kept = grids_from_placements([row for row in rows if row.id not in new_ids and row.floor_id == floor_id])
    others, split = agreed_lines(grids_from_placements([row for row in rows if row.id not in new_ids]),
                                 skip_floor=floor_id)
    result = {"reference": {}, "axes": {}}
    for axis in ("X", "Y"):
        own = (kept.get(floor_id) or {}).get(axis) or {}
        use_own = len(set(own) & set(merged[axis])) >= MIN_COMMON_LINES
        reference = own if use_own else others.get(axis, {})
        result["reference"][axis] = "same_floor" if use_own else "other_floors"
        shift = axis_shift(merged[axis], reference)
        # ほかの階どうしが割れていて基準にできなかった通り芯が、この頁にもある（そろえる相手が決まらない）
        undecided = sorted(set(split.get(axis) or []) & set(merged[axis])) if not use_own else []
        # 割れている通り芯を除いた残りでは決められない時だけ（そろっている通り芯が 2 本以上あれば、そちらで決まる）
        if undecided and shift["status"] == "too_few":
            shift = {**shift, "shift": 0.0, "status": "others_disagree"}
        shift["split_lines"] = undecided
        # この階に前からある部材に合わせた方向は、その階がほかの階とずれたままかもしれない。
        # 前からある部材（人が確認した部材）は動かさないので、ずれの大きさだけを残して知らせる
        shift["floor_offset"] = None
        if use_own:
            against_others = axis_shift(own, others.get(axis, {}))
            if against_others["status"] == "move":
                shift["floor_offset"] = against_others["shift"]
        result["axes"][axis] = shift
    result["dx"], result["dy"] = result["axes"]["X"]["shift"], result["axes"]["Y"]["shift"]
    return result


def unaligned_reasons(plan: dict) -> list[str]:
    """動かせなかった方向と理由（知らせる文に入れる）。動かす必要が無い・動かした方向は入らない"""
    reasons = []
    for axis in ("X", "Y"):
        item = (plan.get("axes") or {}).get(axis) or {}
        status = item.get("status")
        same_floor = (plan.get("reference") or {}).get(axis) == "same_floor"
        if status == "inconsistent":
            reasons.append(f"{axis} 方向: {STATUS_TEXT['inconsistent_same_floor' if same_floor else 'inconsistent']}")
        elif status == "others_disagree":
            reasons.append(f"{axis} 方向: {STATUS_TEXT[status]}")
        elif status == "too_few" and item.get("hint") and abs(item["hint"]) >= MOVE_THRESHOLD_M:
            reasons.append(f"{axis} 方向: {STATUS_TEXT[status]}")
        if item.get("floor_offset"):
            reasons.append(f"{axis} 方向: この階に前からある部材に合わせたため、ほかの階と通り芯の位置が "
                           f"{abs(item['floor_offset']):.3f} m ずれたまま")
    return reasons


async def align_new_members(db: AsyncSession, project_id: UUID, floor_id: UUID, member_ids: list[UUID]) -> dict:
    """この取込で作った部材を、ほかの階と通り芯が重なる位置へ平行移動する。commit は呼び出し側

    返す値: moved（動かした数）・dx・dy・axes（方向ごとの判定）・reference・
    kept_unchecked（動かした時に、この階に前からあって動かしていない部材の数。位置を確かめられなかった時だけ）・
    skipped（この取込の部材なのに、ロック・承認・確認済みで動かさなかった数）
    """
    if not member_ids:
        return {"moved": 0, "dx": 0.0, "dy": 0.0, "axes": {}, "kept_unchecked": 0, "skipped": 0}
    rows = await placement_rows(db, project_id)
    plan = plan_shift(rows, str(floor_id), {str(item) for item in member_ids})
    dx, dy = plan["dx"], plan["dy"]
    moved, kept_unchecked = 0, 0
    if dx or dy:
        ids = [str(item) for item in member_ids]
        moved = (await db.execute(text(f"""
            UPDATE members
            SET pos_x = pos_x + :dx, pos_y = pos_y + :dy,
                relative_x = relative_x + :dx, relative_y = relative_y + :dy,
                geometry = CASE WHEN geometry IS NULL THEN NULL ELSE ST_Translate(geometry, :dx, :dy) END,
                is_anchor = false
            WHERE id = ANY(CAST(:ids AS uuid[]))
              AND floor_id IN (SELECT id FROM floors WHERE project_id = :pid)
              AND {MEMBER_WRITABLE_PREDICATE}
              AND COALESCE(is_confirmed, false) = false
        """), {"dx": dx, "dy": dy, "ids": ids, "pid": project_id})).rowcount
        # ほかの階に合わせて動かした方向で、この階に前からある部材（通り芯で位置を確かめられなかったもの）の数
        moved_by_others = [axis for axis, shift in (("X", dx), ("Y", dy))
                           if shift and plan["reference"][axis] == "other_floors"]
        if moved_by_others:
            kept_unchecked = int((await db.execute(text("""
                SELECT count(*) FROM members m JOIN floors f ON f.id = m.floor_id
                WHERE m.floor_id = :fid AND f.project_id = :pid
                  AND COALESCE(m.is_deleted, false) = false
                  AND NOT (m.id = ANY(CAST(:ids AS uuid[])))
            """), {"fid": floor_id, "pid": project_id, "ids": ids})).scalar_one())
    return {"moved": moved, **plan, "kept_unchecked": kept_unchecked,
            "skipped": (len(member_ids) - moved) if (dx or dy) else 0}
