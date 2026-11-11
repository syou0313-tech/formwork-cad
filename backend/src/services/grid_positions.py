"""階ごとの通り芯の位置（読むだけ）。通り芯の表と、取込が部材に残した通り芯の名前から出す（2026-11-11）。

図面の取込（AI の読取）は通り芯そのものを表（grids）に保存しない（実務の構造図の案件で 0 本）。部材には、
読んだ通り芯の名前（ai_extracted.input_evidence.placement の grid_x・grid_y）と、その通り芯から決めた位置が
残っている。使う所:
  - 型枠の区分の決まりの「通り芯の範囲」（face_classes）
  - 取込の後、階の位置をほかの階とそろえる処理（floor_origin_alignment）
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Iterable, Mapping

# 通り芯の交点に立つ部材（両方向が通り芯で決まる）と、線の部材（直交方向だけ通り芯で決まる）。
# import_reading_adoption の POINT_TYPES・LINE_TYPES と同じ分け方
POINT_TYPES = ("COL", "FND")
LINE_TYPES = ("GIR", "BEM", "FGB", "WAL")
# 同じ名前の通り芯の位置が、この幅を超えて食い違う時は「そろっていない」と見る
ALIGNED_TOLERANCE_M = 0.01

Grids = dict[str, dict[str, dict[str, float]]]   # {階: {"X" | "Y": {通り芯の名前: 座標}}}


def _get(row: Any, key: str, default=None):
    if isinstance(row, Mapping):
        return row.get(key, default)
    return getattr(row, key, default)


def _finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def grids_from_placements(rows: Iterable[Any]) -> Grids:
    """取込が部材に残した「どの通り芯の上か」から、階ごとの通り芯の位置を出す。

    通り芯の交点に立つ柱・基礎は両方向、線の部材（梁・壁）は直交方向だけを使う。読めた偏心は引く。
    同じ通り芯を指す部材が複数ある時は中央値（1 本の読み違いで動かない）。

    外した部材（is_deleted）の扱い: 位置は、外していない部材から決める。外した部材にしか無い通り芯
    （下の階で終わる柱を外した屋上の端の通り芯・部材を確認できずに外した基礎の階の通り芯）は、
    その階・その方向で、外した部材と外していない部材の両方にある通り芯の位置がすべて一致する時だけ足す
    （図面のその位置に描かれていた事実は変わらない）。一致しない・比べる通り芯が無い時は足さない
    （外した部材が、位置をそろえる前の古い位置のままかもしれない。2026-11-11 レビュー）。
    """
    rows = list(rows)
    live = _lines([row for row in rows if not _get(row, "is_deleted", False)])
    trashed = _lines([row for row in rows if _get(row, "is_deleted", False)])
    for floor_id, axes in trashed.items():
        for axis, lines in axes.items():
            known = (live.get(floor_id) or {}).get(axis) or {}
            common = set(known) & set(lines)
            if not common or any(abs(known[label] - lines[label]) > ALIGNED_TOLERANCE_M for label in common):
                continue
            target = live.setdefault(floor_id, {}).setdefault(axis, {})
            for label, coordinate in lines.items():
                target.setdefault(label, coordinate)
    return live


def _lines(rows: Iterable[Any]) -> Grids:
    values: dict[tuple[str, str, str], list[float]] = {}
    for row in rows:
        placement = _get(row, "placement")
        if not isinstance(placement, Mapping):
            continue
        kind, direction = _get(row, "type"), placement.get("direction")
        point = kind in POINT_TYPES
        line = kind in LINE_TYPES
        for axis, key, label_key, offset_key, along in (("X", "pos_x", "grid_x", "offset_x_m", "Y"),
                                                         ("Y", "pos_y", "grid_y", "offset_y_m", "X")):
            label = placement.get(label_key)
            position = _finite(_get(row, key))
            if not (point or (line and direction == along)) or position is None:
                continue
            if not isinstance(label, str) or not label.strip():
                continue
            offset = _finite(placement.get(offset_key)) or 0.0
            values.setdefault((str(_get(row, "floor_id")), axis, label.strip()), []).append(position - offset)
    grids: Grids = {}
    for (floor_id, axis, label), items in values.items():
        grids.setdefault(floor_id, {}).setdefault(axis, {})[label] = round(statistics.median(items), 6)
    return grids


def project_lines(grids: Grids, skip_floor: str | None = None) -> dict[str, dict[str, float]]:
    """案件の通り芯の位置（階をまたいだ中央値）。{"X" | "Y": {名前: 座標}}"""
    values: dict[tuple[str, str], list[float]] = {}
    for floor_id, axes in grids.items():
        if floor_id == skip_floor:
            continue
        for axis, lines in axes.items():
            for label, coordinate in lines.items():
                values.setdefault((axis, label), []).append(coordinate)
    table: dict[str, dict[str, float]] = {"X": {}, "Y": {}}
    for (axis, label), items in values.items():
        table.setdefault(axis, {})[label] = round(statistics.median(items), 6)
    return table


def with_borrowed_lines(grids: Grids) -> Grids:
    """ほかの階とそろっている階へ、その階に無い名前の通り芯を、案件の位置から補う。

    上の階ほど建物が小さく、端の通り芯が描かれていないことがある。そろっている階（その階にある通り芯が
    すべて案件の位置と一致する階）なら、無い名前の通り芯も同じ位置にあると見てよい。
    そろっていない階（階ごとに位置の基準が違う、古い取込の案件）には補わない（位置を取り違えるため）。
    補うのは、その名前の位置が、持っている階の間で一致している通り芯だけ。
    """
    table = project_lines(grids)
    spread: dict[tuple[str, str], float] = {}
    for axes in grids.values():
        for axis, lines in axes.items():
            for label, coordinate in lines.items():
                spread[(axis, label)] = max(spread.get((axis, label), 0.0), abs(coordinate - table[axis][label]))
    out: Grids = {}
    for floor_id, axes in grids.items():
        out[floor_id] = {}
        for axis in ("X", "Y"):
            lines = dict(axes.get(axis) or {})
            aligned = bool(lines) and all(abs(coordinate - table[axis][label]) <= ALIGNED_TOLERANCE_M
                                          for label, coordinate in lines.items())
            if aligned:
                for label, coordinate in table.get(axis, {}).items():
                    if label not in lines and spread[(axis, label)] <= ALIGNED_TOLERANCE_M:
                        lines[label] = coordinate
            if lines:
                out[floor_id][axis] = lines
    return out


async def placement_rows(db, project_id) -> list:
    """案件の部材のうち、取込が通り芯の名前を残したもの（id・階・種類・位置・placement）。外した部材も含む（読むだけ）"""
    from sqlalchemy import text

    return (await db.execute(text("""
        SELECT m.id::text AS id, m.floor_id::text AS floor_id, m.type, m.pos_x, m.pos_y,
               COALESCE(m.is_deleted, false) AS is_deleted,
               m.ai_extracted -> 'input_evidence' -> 'placement' AS placement
        FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid
          AND jsonb_typeof(m.ai_extracted -> 'input_evidence' -> 'placement') = 'object'
    """), {"pid": project_id})).fetchall()


async def load_grids(db, project_id) -> Grids:
    """階ごとの通り芯の位置。通り芯の表（人が登録したもの）を優先し、無い名前は部材の読取から補う（読むだけ）"""
    from sqlalchemy import text

    grids = grids_from_placements(await placement_rows(db, project_id))
    for grid in (await db.execute(text("""
        SELECT g.floor_id::text AS floor_id, upper(g.axis_type) AS axis, g.label, g.coordinate
        FROM grids g JOIN floors f ON f.id = g.floor_id
        WHERE f.project_id = :pid
    """), {"pid": project_id})).fetchall():
        coordinate = _finite(grid.coordinate)
        if coordinate is not None and grid.axis in ("X", "Y") and isinstance(grid.label, str):
            grids.setdefault(grid.floor_id, {}).setdefault(grid.axis, {})[grid.label.strip()] = coordinate
    return with_borrowed_lines(grids)
