"""底盤（地面に打つ床板）の可能性がある床板と、その底面の型枠の量（読むだけ・2026-11-11 の積算準備から移した）。

積算準備（api/readiness.py）と見張り（watches/service.py の数えすぎの恐れの側・2026-11-14 決め 2）が同じ候補を使う。
"""
from __future__ import annotations

import unicodedata
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.base_slab_defaults import base_slab_marker, default_reasons, is_rule_default

# 底盤（基礎スラブ・耐圧盤・土間など地面に打つ床板）とみられる名前（大文字・全角半角をそろえて含むか）
BASE_SLAB_NAME_MARKERS = ("FS", "耐圧", "底盤", "基礎スラブ")
# 「最も低い」床板を底盤の候補にするのは、下端が高さ 0m（階の高さの基準＝ふつう 1 階の床）以下の時だけ（1mm の余裕）
GROUND_LEVEL_TOLERANCE = Decimal("0.001")

# 床板（SLB・SLA）の絶対高さ（下端・上端）と、壁が立つかを読む。読むだけで部材は変えない。
# 土間（DOM）は入れない: 幾何 B は底面を GIR・BEM・SLA・SLB・FGB にしか数えず（CALC の面の選び方）、
# 積算式 A も土間の底面を数えないので、底盤として扱っても数量は変わらない。
# 高さは立体を作る時と同じ 1mm に丸める（spatial_queries.floor_elevation_sql と同じ）。
# 壁が立つ: 壁（WAL）の下端が床板の上端と 1mm 以内で、平面（中心と幅・奥行の矩形）が面積で重なる。
# 形の計算（PostGIS）は使わない（壊れた輪郭で積算準備ごと失敗させない）。
_SLAB_CANDIDATE_ROWS = text("""
    WITH slabs AS (
        SELECT m.id, m.floor_id, f.name AS floor_name, m.name, m.properties, m.bottom_face_policy,
               ROUND((COALESCE(f.elevation, 0) + m.pos_z - m.height / 2)::numeric, 3) AS bottom,
               ROUND((COALESCE(f.elevation, 0) + m.pos_z + m.height / 2)::numeric, 3) AS top,
               m.pos_x - m.width / 2 AS x0, m.pos_x + m.width / 2 AS x1,
               m.pos_y - m.depth / 2 AS y0, m.pos_y + m.depth / 2 AS y1,
               COALESCE(f.elevation, 0) AS floor_elevation
        FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
          AND m.type IN ('SLB', 'SLA')
          AND m.pos_x IS NOT NULL AND m.pos_y IS NOT NULL AND m.pos_z IS NOT NULL
          AND m.width > 0 AND m.depth > 0 AND m.height > 0
    )
    SELECT s.id, s.floor_id, s.floor_name, s.name, s.properties, s.bottom_face_policy, s.bottom,
           (SELECT min(bottom) FROM slabs) AS lowest_bottom,
           (SELECT array_agg(w.name ORDER BY w.name, w.id)
              FROM members w JOIN floors fw ON fw.id = w.floor_id
             WHERE fw.project_id = :pid AND COALESCE(w.is_deleted, false) = false
               AND w.type = 'WAL'
               AND w.pos_x IS NOT NULL AND w.pos_y IS NOT NULL AND w.pos_z IS NOT NULL
               AND w.width > 0 AND w.depth > 0 AND w.height > 0
               AND ABS(ROUND((COALESCE(fw.elevation, 0) + w.pos_z - w.height / 2)::numeric, 3) - s.top) <= 0.001
               AND LEAST(w.pos_x + w.width / 2, s.x1) - GREATEST(w.pos_x - w.width / 2, s.x0) > 0
               AND LEAST(w.pos_y + w.depth / 2, s.y1) - GREATEST(w.pos_y - w.depth / 2, s.y0) > 0
           ) AS walls_on_top
    FROM slabs s
    ORDER BY s.floor_elevation, s.floor_name, s.name, s.id
""")


def _name_markers(name: str | None) -> list[str]:
    """名前に含まれる底盤の印（FS・耐圧・底盤・基礎スラブ）。全角・小文字もそろえて比べる"""
    normalized = unicodedata.normalize("NFKC", name or "").upper()
    return [marker for marker in BASE_SLAB_NAME_MARKERS if marker in normalized]


async def base_slab_candidates(db: AsyncSession, project_id: UUID) -> list[dict]:
    """底盤（地面に打つ床板）の可能性がある床板（底面型枠が「自動」のままのものだけ）。

    基準 第4編第2章第2節 (1)4)② 底盤の型枠は「傾斜部分の面積」で、平らな底面は型枠ではない。
    部材のデータだけでは底盤かどうか決まらないので、候補と理由を示して人に選んでもらう
    （部材のデータは変えない）。候補の条件（どれか 1 つ）:
      案件の床板で最も低い位置（下端）で、高さ 0m（1 階の床の高さ・階の高さの基準）以下にある／
      名前に FS・耐圧・底盤・基礎スラブを含む／取込で地盤上と判定（properties.on_ground）
    「最も低い」だけでは候補にしない: 2 階だけを入力した案件や、階を積み重ねた案件の 1 階の上の床板は
    宙に浮いた床板なので（2026-11-11 実案件の複製の基準の案件・多階の検証用の案件で 27 件ずつ出たのを直した）。
    「上に壁が立つ」は、上の条件で候補になった床板の理由に添えるだけ（それだけでは候補にしない）。
    上の階の壁はふつう床板の上に立つので、それだけで候補にすると 2 階より上の床板がほぼ全部並び、
    「まとめて底盤として扱う」で宙に浮いた床板の底面型枠まで外れてしまう（2026-11-11 レビュー）。
    人が「計上する（床板として）」「計上しない（土間など）」「底盤」のどれかを選んだ床板は候補から外れる。
    """
    rows = (await db.execute(_SLAB_CANDIDATE_ROWS, {"pid": str(project_id)})).mappings().all()
    candidates = []
    for row in rows:
        if row["bottom_face_policy"] is not None:
            continue  # 人が「計上しない／計上する」を選んだ床板は問わない
        if base_slab_marker(row["name"]):
            continue  # 記号 FS・耐圧スラブは計算の前に既定で底盤にする（base_slab_defaults・決定 27）。確かめは別の 1 行
        reasons = []
        if (row["lowest_bottom"] is not None and row["bottom"] == row["lowest_bottom"]
                and row["bottom"] <= GROUND_LEVEL_TOLERANCE):
            reasons.append(f"案件の床板で最も低く、高さ 0m（1 階の床の高さ）以下にあります"
                           f"（下端 {float(row['bottom']):.3f}m）")
        for marker in _name_markers(row["name"]):
            reasons.append(f"名前に「{marker}」を含みます")
        properties = row["properties"] if isinstance(row["properties"], dict) else {}
        if properties.get("on_ground") is True:
            reasons.append("取込で地盤上の床と判定されています")
        if not reasons:
            continue
        walls = row["walls_on_top"] or []
        if walls:  # 槽の底などの見分けの手掛かり（これだけでは候補にしない）
            shown = "・".join(str(name) for name in walls[:3] if name) or "壁"
            more = f" ほか {len(walls) - 3} 枚" if len(walls) > 3 else ""
            reasons.append(f"上に壁が立っています（{shown}{more}）")
        if reasons:
            candidates.append({"id": str(row["id"]), "floor_id": str(row["floor_id"]),
                               "floor_name": row["floor_name"], "name": row["name"],
                               "reasons": reasons})
    return candidates


# 候補の床板の、最後の計算で数えた底面の型枠（底受けの内訳と同じ保存値・採用値と同じ出所の根拠を読む）。
# 手で固定した部材・未計算・内訳の無い根拠は None（量の分からない候補）。
_CANDIDATE_BOTTOMS = text("""
    SELECT m.id::text AS id, m.type, m.is_locked, m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume,
           (SELECT r.input_values -> 'bottom_formwork' FROM calculation_reasons r
             WHERE r.project_id = :pid AND r.member_id = m.id AND r.calculation_type = 'formwork_b'
             ORDER BY r.created_at DESC, r.id DESC LIMIT 1) AS bottom_b,
           (SELECT r.input_values -> 'bottom_formwork' FROM calculation_reasons r
             WHERE r.project_id = :pid AND r.member_id = m.id AND r.calculation_type = 'formwork'
             ORDER BY r.created_at DESC, r.id DESC LIMIT 1) AS bottom_a
    FROM members m
    WHERE m.id = ANY(CAST(:ids AS uuid[]))
""")


async def candidate_bottom_areas(db: AsyncSession, project_id: UUID, ids: list[str]) -> dict[str, float | None]:
    """候補の床板ごとの、合計に入っている底面の型枠（㎡）。採用値の出所（quantity_read_service.adopt）と同じ根拠を読む"""
    from src.services.bottom_formwork import BottomFormwork
    from src.services.quantity_read_service import adopt

    if not ids:
        return {}
    areas: dict[str, float | None] = {}
    for row in (await db.execute(_CANDIDATE_BOTTOMS, {"pid": str(project_id), "ids": list(ids)})).fetchall():
        quantity, _volume, source = adopt(row)
        raw = row.bottom_b if source == "geometry_b" else row.bottom_a if source == "estimation_a" else None
        net = None
        if quantity is not None and raw is not None:
            try:
                data = BottomFormwork.model_validate(raw)
                if data.source == ("geometry_b" if source == "geometry_b" else "formula_a"):
                    net = data.net_area_m2
            except ValidationError:
                net = None
        areas[row.id] = None if net is None else float(net)
    return areas


async def base_slab_default_rows(db: AsyncSession, project_id: UUID) -> list[dict]:
    """既定で底盤として扱う床板（既定を当てた床板と、次の計算で当てる床板）。積算準備の確かめの 1 行に出す"""
    rows = (await db.execute(_SLAB_CANDIDATE_ROWS, {"pid": str(project_id)})).mappings().all()
    found = []
    for row in rows:
        marker = base_slab_marker(row["name"])
        pending = row["bottom_face_policy"] is None and marker is not None
        if pending or is_rule_default(row["bottom_face_policy"], row["properties"]):
            found.append({"id": str(row["id"]), "floor_id": str(row["floor_id"]),
                          "floor_name": row["floor_name"], "name": row["name"],
                          "reasons": default_reasons(marker), "pending": pending})
    return found


async def base_slab_candidates_with_bottoms(db: AsyncSession, project_id: UUID) -> list[dict]:
    """候補に、最後の計算で数えた底面の型枠（bottom_m2・分からなければ None）を添える"""
    candidates = await base_slab_candidates(db, project_id)
    areas = await candidate_bottom_areas(db, project_id, [c["id"] for c in candidates])
    return [{**c, "bottom_m2": areas.get(c["id"])} for c in candidates]
