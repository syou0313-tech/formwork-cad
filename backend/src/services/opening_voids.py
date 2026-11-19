"""壁の開口の空きは、ほかの部材と接していない（2026-11-19・決まり先行方式の計画 A-3 の (a)）。

公共建築数量積算基準（令和5年改定）第4編第2章第2節 1(2)2): 接続部は「さきの部分」の型枠を差し引く。
開口（1 か所当たり見付面積が案件の下限〈既定 0.5㎡〉を超えるもの）の所は壁が無いので、接続部ではない。
例: 腰壁の上の大梁（開口が梁の下端まで空いている・垂壁なし）は、腰壁の箱の天端を底面の接続として引かない。

積算式 A（部材の箱）と形の計算 B（立体の面）の両方が、相手の壁の箱で接する範囲を測ってから、
この空きの範囲を面の平面の 2 次元座標で除く。空きは開口の立体（openings.geometry）の外接の箱で持つ。
下限以下の開口は型枠を差し引かない（壁の型枠を引かない）ので、空きとしても扱わない（壁があるものとして接続を判定する）。

扱わないもの（今までどおり壁の箱で接続を判定する）:
- 円形の開口（外接の箱は空きより大きい。壁の端に掛かる円形の開口は想定しない）
- 長手が軸に沿わない壁（開口の外接の箱が空きより大きくなる）
- 開口の立体がまだ無い時（積算式 A だけを単独で呼んだ時。計算の処理では形の計算 B が先に作る）
"""
from __future__ import annotations

from shapely.geometry import box
from shapely.ops import unary_union
from sqlalchemy import text

from src.services.calculation_constants import opening_deduction_area

# 面と空きが接しているとみなす距離（m）。形の計算 B の接続の届く距離（2.25mm）と同じ大きさ
VOID_REACH = 0.0025

_VOIDS_SQL = text("""
    SELECT o.member_id, o.width, o.height, o.area, o.shape,
           ST_XMin(o.geometry) AS x0, ST_XMax(o.geometry) AS x1,
           ST_YMin(o.geometry) AS y0, ST_YMax(o.geometry) AS y1,
           ST_ZMin(o.geometry) AS z0, ST_ZMax(o.geometry) AS z1,
           m.pos_x, m.pos_y, COALESCE(m.pos_z, 0) + COALESCE(f.elevation, 0) AS center_z,
           m.geometry IS NOT NULL
               AND ABS(ST_Area(ST_Envelope(m.geometry)) - ST_Area(m.geometry)) <= 1e-6 AS axis_aligned
    FROM openings o
    JOIN members m ON m.id = o.member_id
    JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND m.type = 'WAL' AND o.geometry IS NOT NULL
      AND COALESCE(m.is_deleted, false) = false
""")


def large_opening_voids(rows, threshold: float) -> dict[str, dict]:
    """開口の行から、壁ごとの空きの箱（絶対座標 x0, x1, y0, y1, z0, z1）と壁の中心を返す。

    下限（threshold）以下の開口・円形・軸に沿わない壁は除く（上の説明）。
    返り値: {壁の id: {"center": (x, y, z), "voids": [箱, ...]}}
    """
    out: dict[str, dict] = {}
    for r in rows:
        if getattr(r, "shape", None) == "circle" or not getattr(r, "axis_aligned", False):
            continue
        if opening_deduction_area(r.width, r.height, getattr(r, "area", None)) <= threshold:
            continue
        entry = out.setdefault(str(r.member_id), {
            "center": (float(r.pos_x or 0), float(r.pos_y or 0), float(r.center_z or 0)),
            "voids": [],
        })
        entry["voids"].append(tuple(float(v) for v in (r.x0, r.x1, r.y0, r.y1, r.z0, r.z1)))
    return out


async def load_large_opening_voids(db, project_id, threshold: float) -> dict[str, dict]:
    rows = (await db.execute(_VOIDS_SQL, {"pid": str(project_id)})).fetchall()
    return large_opening_voids(rows, threshold)


def void_rectangle(face_axis: str, face_plane: float, void, reach: float = VOID_REACH):
    """空きの箱が面の平面に届く時、その範囲を面の平面の 2 次元座標の矩形で返す。届かなければ None。

    面の 2 次元座標は形の計算 B の接続の範囲と同じ: x の面は (y, z)、y の面は (x, z)、z の面は (x, y)。
    """
    x0, x1, y0, y1, z0, z1 = void
    low, high = {"x": (x0, x1), "y": (y0, y1), "z": (z0, z1)}[face_axis]
    if not (low - reach <= face_plane <= high + reach):
        return None
    if face_axis == "x":
        return box(y0, z0, y1, z1)
    if face_axis == "y":
        return box(x0, z0, x1, z1)
    return box(x0, y0, x1, y1)


def without_voids(region, face_axis: str, face_plane: float, voids, reach: float = VOID_REACH):
    """接続の範囲から空きを除いた範囲と、除いた面積。空きが届かなければ元の範囲と 0。"""
    holes = [rect for rect in (void_rectangle(face_axis, face_plane, v, reach) for v in voids or ())
             if rect is not None and rect.intersects(region)]
    if not holes:
        return region, 0.0
    rest = region.difference(unary_union(holes))
    removed = max(region.area - rest.area, 0.0)
    if removed <= 1e-12:
        return region, 0.0
    return rest, removed
