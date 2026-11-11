"""取込んだ頁の部材の位置を、ほかの階と通り芯が重なるようにそろえる（平行移動・2026-11-11）。

取込は、頁ごとに「位置の基準の柱」を原点 (0, 0) にして部材を置く（CoordinateResolverService）。
階によって建物の大きさが違うと、基準の柱が別の通り芯の上になり、階ごとに原点がずれる。
実務の構造図（4 階建て）では、基礎〜2 階は XA1 が 0、3 階〜屋上は XA2 が 0 になり、上の階が 1 スパン
（8.4m）ずれて登録されていた（階をまたぐ接続の判定と、立体の表示が合わない）。

部材には、読んだ通り芯の名前と、そこから決めた位置が残っている（grid_positions）。同じ名前の通り芯が
ほかの階と同じ位置になるように、この頁から読んだ部材をまとめて平行移動する。

- 動かすのは、この取込で作った部材だけ（人が確認した部材・前からある部材は動かさない）
- この階に前からある部材（置き換えで残した確認済みの部材）が通り芯を持っていれば、それに合わせる
  （階の中で位置が食い違わないことを優先する）。無ければ、ほかの階の中央値に合わせる
- 共通の通り芯が 2 本以上あり、ずれの大きさがそろっている（2cm 以内）方向だけ動かす。
  1 本しか無い・間隔が合わない時は動かさず、知らせる（推測で動かさない）
- 動かした階の「位置の基準の柱」の印は外す（その柱はもう原点に無い）
"""
from __future__ import annotations

import statistics
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.grid_positions import PLACEMENT_ROWS_SQL, grids_from_placements, project_lines

MIN_COMMON_LINES = 2
CONSISTENT_TOLERANCE_M = 0.02
MOVE_THRESHOLD_M = 0.001


def axis_shift(mine: dict[str, float], reference: dict[str, float]) -> dict:
    """1 方向のずれ。{shift, common, spread, status}。status: aligned / move / too_few / inconsistent"""
    common = sorted(set(mine) & set(reference))
    if len(common) < MIN_COMMON_LINES:
        return {"shift": 0.0, "common": len(common), "spread": None, "status": "too_few"}
    diffs = [reference[label] - mine[label] for label in common]
    spread = max(diffs) - min(diffs)
    if spread > CONSISTENT_TOLERANCE_M:
        return {"shift": 0.0, "common": len(common), "spread": round(spread, 3), "status": "inconsistent"}
    shift = round(statistics.median(diffs), 3)
    status = "move" if abs(shift) >= MOVE_THRESHOLD_M else "aligned"
    return {"shift": shift if status == "move" else 0.0, "common": len(common), "spread": round(spread, 3),
            "status": status}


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
    others = project_lines(grids_from_placements([row for row in rows if row.id not in new_ids]), skip_floor=floor_id)
    result = {"reference": {}, "axes": {}}
    for axis in ("X", "Y"):
        own = (kept.get(floor_id) or {}).get(axis) or {}
        use_own = len(set(own) & set(merged[axis])) >= MIN_COMMON_LINES
        reference = own if use_own else others.get(axis, {})
        result["reference"][axis] = "same_floor" if use_own else "other_floors"
        result["axes"][axis] = axis_shift(merged[axis], reference)
    result["dx"], result["dy"] = result["axes"]["X"]["shift"], result["axes"]["Y"]["shift"]
    return result


async def align_new_members(db: AsyncSession, project_id: UUID, floor_id: UUID, member_ids: list[UUID]) -> dict:
    """この取込で作った部材を、ほかの階と通り芯が重なる位置へ平行移動する。commit は呼び出し側"""
    if not member_ids:
        return {"moved": 0, "dx": 0.0, "dy": 0.0, "axes": {}}
    rows = (await db.execute(text(PLACEMENT_ROWS_SQL), {"pid": project_id})).fetchall()
    plan = plan_shift(rows, str(floor_id), {str(item) for item in member_ids})
    dx, dy = plan["dx"], plan["dy"]
    moved = 0
    if dx or dy:
        moved = (await db.execute(text("""
            UPDATE members
            SET pos_x = pos_x + :dx, pos_y = pos_y + :dy,
                relative_x = relative_x + :dx, relative_y = relative_y + :dy,
                geometry = CASE WHEN geometry IS NULL THEN NULL ELSE ST_Translate(geometry, :dx, :dy) END,
                is_anchor = false
            WHERE id = ANY(CAST(:ids AS uuid[]))
        """), {"dx": dx, "dy": dy, "ids": [str(item) for item in member_ids]})).rowcount
    return {"moved": moved, **plan}


async def align_floor(db: AsyncSession, project_id: UUID, floor_id: UUID) -> dict:
    """階の部材すべてを、ほかの階にそろえる（取込済みの案件の手当て用。人が確認した部材も一緒に動かす）"""
    ids = (await db.execute(text("SELECT id FROM members WHERE floor_id = :fid"), {"fid": floor_id})).scalars().all()
    return await align_new_members(db, project_id, floor_id, list(ids))
