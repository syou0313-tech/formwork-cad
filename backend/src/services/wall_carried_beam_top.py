"""階の中間にある壁付きの梁の上面の型枠 — 判定と面積の唯一の情報源（2026-11-28・優先表 順 0 の ⑥・決定 15）

## 規定（一次情報）

公共建築数量積算基準（令和5年改定）第4編第2章第2節 1 通則 (2) 型枠 5):
    「階段の踏面及び階の中間にある壁付きの梁の上面は、その部分の上面型枠を計測・計算の対象とする。」

型枠は原則として側面と底面を数える（同 1)）ので、梁の上面は数えない。階の中間（床の高さでない所）にあって、
上に壁が続く梁は、打ち込む時に壁の脇の梁の上面を型枠で押さえるので、その部分を数える。階段の踏面は
`estimation_service._calc_stairs` が数える。それまで製品に「壁付き」の扱いは 0 件だった（grep）。

## 判定（読み方。条文に無い所は判断で、`decided.md` に書いた）

- 対象は大梁・小梁（GIR・BEM）。基礎梁は基礎の区分で、上面は土間・床の高さなので対象にしない。
- 壁付き: 梁の上面より上へ続く壁（WAL）が、梁の上面と平面で重なる（梁の上に載る・梁を貫いて上へ続く）。
  壁が下にだけある梁は、上面がその打ち込みの上端で型枠で押さえないので数えない。
- 階の中間: 梁の上面が、どの階の床の高さ（階の高さ）からも床の高さの帯（既定 0.15m・案件の設定）より離れ、
  梁の上面の高さで床板・土間が梁に接していない（床板の厚さの範囲に上面がない。2mm 以下のすき間は接している
  とみなす＝面の接触の `CONTACT_GAP_M` と同じ）。床の高さの梁の上面は、床の
  打ち上がりの面（打継ぎ）なので数えない。
- 数える面: 梁の平面の形から、上面のすぐ上にある部材（壁・柱・梁・床板・階段など躯体の部材）の平面の形と、
  同じ高さの上面で交わる梁のうち「さきの部分」の梁との重なりを除いた面積。壁の開口の下は開口の見込（通則 (2)3)
  「見込部分の型枠は計測の対象としない」）なので、壁の平面の形のまま除く。
- 1 か所 1.0㎡ 以下の欠除の規定（通則 (2)2)）は接続部の控除の話で、ここで足す面には当てない。

## A 系統・B 系統の両方に足す

傾斜上面（`slope_formwork.py`）と同じく、積算式 A（`formwork_area`）と形の計算 B（`formwork_area_sfcgal`）の両方に、
この 1 つの関数の値を足す。B の面の計算は上面を数えない（SQL で除いている）ので、面の接触からは出ない。
部材の位置は、両系統とも DB の同じ行（平面の形 `geometry`・高さは立体を作る式と同じ丸め）から読む。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from shapely import wkt as shapely_wkt
from shapely.geometry import box
from shapely.ops import unary_union
from shapely.strtree import STRtree
from sqlalchemy import text

from src.services.calculation_constants import CONTACT_GAP_M, member_precedes, resolve_same_type_order
from src.utils.jis_round import jis_round

# 上面を数える梁の種類
WALL_CARRIED_BEAM_TYPES = ('GIR', 'BEM')
# 「壁付き」の壁の種類（パラペット・手摺壁・擁壁は「その他」「基礎」の区分の部材で、通則の「壁」に入れない・判断）
CARRIED_WALL_TYPES = ('WAL',)
# 上面と同じ高さなら床の打ち上がりとみなす床の種類
POUR_SURFACE_TYPES = ('SLB', 'SLA', 'DOM')
# 上に載っても躯体の接続ではない部材（開口・その他・特殊型枠）。階段は、箱でも上面を塞ぐ所は数えない
NOT_COVERING_TYPES = frozenset({'OPN', 'OTH', 'MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC'})
# 高さの一致を見る幅（m）。立体は 0.5mm 格子で作るので 1mm で同じ高さとみなす
LEVEL_TOL = 0.001
# 床の高さの帯（m）。梁の上面が階の床の高さからこの幅の内（上下とも）なら床の梁とみなす。図面の梁の天端は
# 「FL−10」「FL−50」のように床の高さから少し下げて描くことが多く、1mm の一致では床の梁を階の中間の梁と取り違える
# （岐阜の写しで上面 FL−10 の床の梁 10 本・2026-11-28 に確かめた）。既定は床板の厚さの目安 0.15m（判断）。
# 案件の設定 `wall_carried_top_floor_band_m` で変えられる
FLOOR_BAND_DEFAULT = 0.15
FLOOR_BAND_SETTING = "wall_carried_top_floor_band_m"
_EPS = 1e-9

STANDARD_CLAUSE = "基準 第4編第2章第2節1(2)5)「階の中間にある壁付きの梁の上面」"


@dataclass(frozen=True)
class Block:
    """部材の平面の形と、絶対の高さの範囲（下端・上端）"""
    id: str
    type: str
    name: str
    plan: Any  # shapely の多角形（形が無い部材は None）
    z0: float
    z1: float


def resolve_floor_band(settings) -> float:
    """床の高さの帯（m）。未設定・不正値は既定 0.15（slope_formwork.resolve_slope_n と同じ扱い）"""
    raw = (settings or {}).get(FLOOR_BAND_SETTING)
    if raw is None or isinstance(raw, bool):
        return FLOOR_BAND_DEFAULT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return FLOOR_BAND_DEFAULT
    return value if math.isfinite(value) and value >= 0 else FLOOR_BAND_DEFAULT


def _same_type_key(block: Block, ns_first: bool) -> tuple:
    """spatial_queries._same_type_order_key と同じ鍵（東西・南北の順、南、西、ID の文字列）"""
    x0, y0, x1, y1 = block.plan.bounds
    east_west = (x1 - x0) >= (y1 - y0)
    return (0 if east_west != ns_first else 1, y0, x0, block.id)


def _precedes(other: Block, beam: Block, settings) -> bool:
    if other.type != beam.type:
        return member_precedes(other.type, beam.type, settings)
    ns_first = resolve_same_type_order(settings) == "ns_first"
    return _same_type_key(other, ns_first) < _same_type_key(beam, ns_first)


def wall_carried_top_area(beam: Block, others, floor_levels, settings=None) -> tuple[float, list[str]]:
    """梁 1 本の上面の型枠（㎡）と根拠文。対象でない梁は (0.0, [])、壁付きでも数えない梁は (0.0, [理由])。"""
    if beam.type not in WALL_CARRIED_BEAM_TYPES or beam.plan is None or beam.plan.area <= _EPS:
        return 0.0, []
    top = beam.z1
    others = [o for o in others if o.id != beam.id and o.plan is not None and not o.plan.is_empty]
    # 同じ高さの上面で交わる梁の重なりは、さきの部分の梁の上面（1 回だけ数える）。この梁の上面はそれを除いた所
    crossings = [o for o in others if o.type in WALL_CARRIED_BEAM_TYPES and abs(o.z1 - top) <= LEVEL_TOL
                 and o.plan.intersection(beam.plan).area > _EPS and _precedes(o, beam, settings)]
    own = beam.plan.difference(unary_union([o.plan for o in crossings])) if crossings else beam.plan
    walls = [o for o in others if o.type in CARRIED_WALL_TYPES
             and o.z0 <= top + LEVEL_TOL and o.z1 > top + LEVEL_TOL
             and o.plan.intersection(own).area > _EPS]
    if not walls:
        return 0.0, []
    wall_names = "・".join(sorted({w.name for w in walls}))
    band = resolve_floor_band(settings)
    level = next((lv for lv in floor_levels if abs(lv - top) <= band + LEVEL_TOL), None)
    if level is not None:
        return 0.0, [f"上に壁（{wall_names}）が続くが、梁の上面 {top:.3f} m は階の床の高さ（{level:.3f} m）から"
                     f"{band:.2f} m の内で階の中間でない → 上面の型枠を数えない（{STANDARD_CLAUSE}）"]
    # 梁の上面の高さが床板の厚さの範囲にあり、床板が梁に接する＝床の打ち上がり（打継ぎ）の高さの梁
    pour = [o for o in others if o.type in POUR_SURFACE_TYPES
            and o.z0 - LEVEL_TOL <= top <= o.z1 + LEVEL_TOL
            and o.plan.distance(beam.plan) <= CONTACT_GAP_M + LEVEL_TOL]
    if pour:
        names = "・".join(sorted({o.name for o in pour}))
        return 0.0, [f"上に壁（{wall_names}）が続くが、梁の上面 {top:.3f} m の高さで床（{names}）が接する"
                     f"＝床の打ち上がりの面 → 上面の型枠を数えない（{STANDARD_CLAUSE}）"]
    covering = [o for o in others if o.type not in NOT_COVERING_TYPES
                and o.z0 <= top + LEVEL_TOL and o.z1 > top + LEVEL_TOL
                and o.plan.intersection(own).area > _EPS]
    gross = beam.plan.area
    crossed = gross - own.area
    covered = unary_union([o.plan for o in covering]).intersection(own).area if covering else 0.0
    area = max(own.area - covered, 0.0)
    parts = [f"上に載る部材（{'・'.join(sorted({o.name for o in covering}))}）{jis_round(covered, 2)} m²"]
    if crossings:
        parts.insert(0, f"さきの部分の梁との交わり（{'・'.join(sorted({o.name for o in crossings}))}）"
                        f"{jis_round(crossed, 2)} m²")
    return area, [
        f"階の中間にある壁付きの梁の上面（上面 {top:.3f} m・壁 {wall_names}）: 上面 {jis_round(gross, 2)} m²"
        f" − {' − '.join(parts)} = 計上 {jis_round(area, 2)} m²（{STANDARD_CLAUSE}）"
    ]


def _plan(row):
    if getattr(row, "plan_wkt", None):
        try:
            shape = shapely_wkt.loads(row.plan_wkt)
            if not shape.is_empty:
                return shape
        except Exception:  # 形が読めない時は入力の箱で測る（立体の生成が失敗する部材は別に計算から外れる）
            pass
    w, d = float(row.width or 0), float(row.depth or 0)
    if w <= 0 or d <= 0:
        return None
    x, y = float(row.pos_x or 0), float(row.pos_y or 0)
    return box(x - w / 2, y - d / 2, x + w / 2, y + d / 2)


# 立体を作る式（spatial_queries.generated_solid_sql）と同じ丸めの下端と高さ
# 組織の範囲の検査（tests/test_org_scope.py）が WHERE の project_id の縛りを読めるよう、text() に文字のまま渡す
_ROWS_SQL = text("""
    SELECT m.id::text AS id, m.type, m.name, m.width, m.depth, m.pos_x, m.pos_y,
           ST_AsText(m.geometry, 17) AS plan_wkt,
           (ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005
            + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
            - GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001) / 2.0)::float8 AS z0,
           GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001)::float8 AS h
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = CAST(:pid AS uuid)
      AND COALESCE(m.is_deleted, false) = false
""")


async def load_wall_carried_beam_tops(db, project_id) -> dict[str, tuple[float, list[str]]]:
    """案件の梁ごとの {部材の id の文字列: (上面の型枠の㎡, 根拠文)}。壁付きでない梁は入れない。

    積算式 A（estimation_service.calculate_project）と形の計算 B（compute_formwork_breakdown）が同じこの関数を通る。
    """
    rows = (await db.execute(_ROWS_SQL, {"pid": str(project_id)})).fetchall()
    if not any(r.type in WALL_CARRIED_BEAM_TYPES for r in rows) or not any(r.type in CARRIED_WALL_TYPES for r in rows):
        return {}
    settings = (await db.execute(text("SELECT settings FROM projects WHERE id = CAST(:pid AS uuid)"),
                                 {"pid": str(project_id)})).scalar()
    levels = [float(v) for v in (await db.execute(text(
        "SELECT DISTINCT ROUND(COALESCE(elevation, 0)::numeric, 3)::float8 FROM floors "
        "WHERE project_id = CAST(:pid AS uuid)"), {"pid": str(project_id)})).scalars().all()]
    blocks = [Block(id=r.id, type=r.type, name=r.name or "", plan=_plan(r), z0=float(r.z0), z1=float(r.z0) + float(r.h))
              for r in rows]
    shaped = [b for b in blocks if b.plan is not None and not b.plan.is_empty]
    tree = STRtree([b.plan for b in shaped])
    out = {}
    for beam in shaped:
        if beam.type not in WALL_CARRIED_BEAM_TYPES:
            continue
        reach = CONTACT_GAP_M + LEVEL_TOL  # 接しているとみなすすき間（面の接触と同じ 2mm）
        near = [shaped[i] for i in tree.query(beam.plan.buffer(reach))
                if shaped[i].plan.distance(beam.plan) <= reach]
        area, reasons = wall_carried_top_area(beam, near, levels, settings)
        if reasons:
            out[beam.id] = (area, reasons)
    return out
