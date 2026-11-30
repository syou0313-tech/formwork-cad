"""最下階の柱の決め（lowest_column.decide_columns）を案件の部材から作り、計算の根拠の行に残す（2026-11-14）。

計算のたびに（形の計算の立体を作る直前に）全部の柱の決めを作り直し、calculation_reasons の
calculation_type='lowest_column' の行に書く。立体を作る式（spatial_queries.generated_solid_sql の column_bottoms）は
この行の solid_bottom を柱の下端に使う。部材のデータ（読みの結果の位置・寸法）は書き換えない。
積算式 A（estimation_service）も同じ部品で決めを作るので、両方の系統で柱の下端が同じになる。
"""
from __future__ import annotations

import json
import uuid
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import FOUNDATION_BEAM_COLUMN_THROUGH, resolve_foundation_beam_column
from src.services.lowest_column import (
    ColumnDecision,
    FoundationColumn,
    PlacementMember,
    decide_columns,
    resolve_lowest_column_setting,
    zone_volumes,
)

LOWEST_COLUMN_REASON_TYPE = "lowest_column"
LOWEST_COLUMN_REASON_VERSION = 1
LOWEST_COLUMN_RULE = "公共建築数量積算基準 第4編第1章第2節(2) 最下階の柱は基礎梁上面から・基礎柱は独立基礎上面から"
_PLACEMENT_TYPES = ("COL", "FGB", "FND", "SLB", "SLA", "DOM", "GIR", "BEM")

# 立体を作る式と同じ丸めで箱の上下端を作る（pos_z は 0.5mm 格子・階の高さと高さは 1mm）。
# 高さ 0 の柱（未計算の候補）も下端は読む（立体は作られないが、見張りの問いには使う）。
# 輪郭は立体を作る式と同じ 0.5mm 格子の輪郭（spatial_queries.snapped_footprint_sql）。軸に平行な長方形でない部材（回転・
# 多角形）だけ、置かれ方を輪郭で見る（2026-11-14 壁打ち。箱で見ると斜めの基礎梁で接する・重なるが黙って外れる）
_PLACEMENT_ROWS = text("""
    SELECT m.id, m.type, m.name, f.name AS floor_name,
           ROUND(COALESCE(f.elevation, 0)::numeric, 3)::float AS elevation,
           m.pos_x, m.pos_y, m.width, m.depth,
           (ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
            - GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001) / 2.0)::float AS z0,
           (ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
            + GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001) / 2.0)::float AS z1,
           m.bottom_face_policy, m.location_type, m.properties,
           (COALESCE(m.is_locked, false) OR COALESCE(m.is_locked_by_approval, false)) AS is_frozen,
           ST_AsBinary(g.footprint) AS footprint_wkb,
           COALESCE(ST_Equals(g.footprint, ST_Envelope(g.footprint)), true) AS is_axis_box,
           ST_XMin(g.footprint) AS fx0, ST_XMax(g.footprint) AS fx1, ST_YMin(g.footprint) AS fy0, ST_YMax(g.footprint) AS fy1
    FROM members m JOIN floors f ON f.id = m.floor_id
    CROSS JOIN LATERAL (SELECT CASE WHEN m.geometry IS NULL OR ST_IsEmpty(m.geometry) THEN NULL
                                    ELSE ST_Force2D(ST_MakeValid(ST_SnapToGrid(m.geometry, 0.0005))) END AS footprint) g
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
      AND m.type = ANY(:types)
      AND m.pos_x IS NOT NULL AND m.pos_y IS NOT NULL AND m.pos_z IS NOT NULL
      AND m.width > 0 AND m.depth > 0 AND m.height >= 0
    ORDER BY m.id
""")


def _oblique_footprint(row):
    """軸に平行な長方形でない輪郭（回転・多角形）なら shapely の輪郭、そうでなければ None（箱で見る）"""
    if row["is_axis_box"] or row["footprint_wkb"] is None:
        return None
    from shapely import wkb

    shape = wkb.loads(bytes(row["footprint_wkb"]))
    return None if shape.is_empty or shape.area <= 1e-9 else shape


def _properties(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


async def load_placement(db: AsyncSession, project_id: UUID, frozen: set | None = None) -> list[PlacementMember]:
    """案件の部材の箱。frozen を渡すと、人が数量を固定した部材（ロック・承認）の id を入れる（その柱の決めの行は書き直さない）。
    柱ごとの答えは見張りの答え（watches/lowest_columns.answered_choices）から作る（decide_with_answers）。
    """
    from src.services.base_slab_candidates import base_slab_candidates

    candidate_ids = {c["id"] for c in await base_slab_candidates(db, project_id)}
    rows = (await db.execute(_PLACEMENT_ROWS, {"pid": str(project_id), "types": list(_PLACEMENT_TYPES)})).mappings().all()
    members = []
    for row in rows:
        props = _properties(row["properties"])
        member_id = str(row["id"])
        half_w, half_d = float(row["width"]) / 2, float(row["depth"]) / 2
        z0, z1 = float(row["z0"]), float(row["z1"])
        if row["type"] == "COL" and z1 - z0 <= 0.0015:
            z1 = z0   # 高さ 0 の柱は下端だけ（立体を作る式の 1mm の下駄を足さない）
        watch_fill = props.get("watch_fill") if isinstance(props.get("watch_fill"), dict) else {}
        x0, x1 = float(row["pos_x"]) - half_w, float(row["pos_x"]) + half_w
        y0, y1 = float(row["pos_y"]) - half_d, float(row["pos_y"]) + half_d
        footprint = _oblique_footprint(row)
        if footprint is not None:
            x0, y0, x1, y1 = footprint.bounds
        elif row["fx0"] is not None and max(abs(float(row["fx0"]) - x0), abs(float(row["fx1"]) - x1),
                                            abs(float(row["fy0"]) - y0), abs(float(row["fy1"]) - y1)) > 0.001:
            # 輪郭は軸に平行な長方形だが、位置と幅・奥行きの箱と 1mm を超えて違う（90 度回した部材など）。形の計算の
            # 立体と同じ輪郭の箱で見る（ふつうの部材は 0.5mm の格子の差だけなので、今までどおり位置と寸法の箱）
            x0, x1, y0, y1 = float(row["fx0"]), float(row["fx1"]), float(row["fy0"]), float(row["fy1"])
        members.append(PlacementMember(
            id=member_id, type=row["type"], name=row["name"] or "", floor_name=row["floor_name"] or "",
            floor_elevation=float(row["elevation"]), x0=x0, x1=x1, y0=y0, y1=y1, z0=z0, z1=z1,
            bottom_face_policy=row["bottom_face_policy"],
            is_upstand=watch_fill.get("part") == "upstand",
            is_equipment=row["location_type"] == "EQUIPMENT_FOUNDATION",
            is_pedestal=row["type"] == "COL" and props.get("column_role") == "pedestal",
            is_base_candidate=member_id in candidate_ids, footprint=footprint))
        if frozen is not None and row["is_frozen"]:
            frozen.add(member_id)
    return members


def decide_with_answers(members: list[PlacementMember], setting: str, settings: dict | None):
    """見張りの答えを当てた柱ごとの決め。→ (答えを当てる前の決め, 問いのまとまり, 当てた後の決め, 柱ごとの答え)

    問いの鍵と指紋は答えを当てる前の決めから作るので、答えで問いが動かない（watches/lowest_columns.py）。
    """
    from src.services.watches.lowest_columns import answered_choices, group_columns

    base = decide_columns(members, setting, {})
    groups = group_columns(base, members)
    choices = answered_choices(groups, settings)
    return base, groups, (decide_columns(members, setting, choices) if choices else base), choices


async def _settings(db: AsyncSession, project_id: UUID) -> dict | None:
    row = (await db.execute(text("SELECT settings FROM projects WHERE id = :pid"), {"pid": str(project_id)})).fetchone()
    return row.settings if row else None


_STORED_DECISIONS = text("""
    SELECT DISTINCT ON (r.member_id) r.member_id, r.input_values
    FROM calculation_reasons r
    WHERE r.project_id = :pid AND r.calculation_type = :ctype AND r.member_id = ANY(:ids)
    ORDER BY r.member_id, r.created_at DESC, r.id DESC
""")


def stored_decision(member_id: str, values) -> ColumnDecision | None:
    """根拠の行（lowest_column）に記録した決めを読み戻す（読めない行は None）"""
    values = _properties(values)
    try:
        foundation = values.get("foundation_column")
        column = None
        if isinstance(foundation, dict) and foundation.get("top") is not None and foundation.get("bottom") is not None:
            column = FoundationColumn(float(foundation["top"]), float(foundation["bottom"]),
                                      str(foundation.get("state") or ""), str(foundation.get("reason") or ""), None)
        return ColumnDecision(member_id, str(values.get("kind") or ""), str(values.get("state") or ""),
                              float(values["original_bottom"]), float(values["bottom"]), str(values.get("reason") or ""),
                              None, column)
    except (KeyError, TypeError, ValueError):
        return None


async def project_decisions(db: AsyncSession, project_id: UUID, settings: dict | None = None, *,
                            frozen_as_recorded: bool = False
                            ) -> tuple[dict[str, ColumnDecision], str, dict[str, str]]:
    """案件の柱ごとの決め（見張りの答えを当てた後）・案件の設定の値・柱ごとの答え（DB に書かない）。

    frozen_as_recorded（積算式 A）: 人が数量を固定した柱（ロック・承認）は、形の計算と同じく記録した決めの行を使う
    （行が無ければ延ばさない）。形の計算は固定した柱の行を書き直さず、その行（無ければ元の下端）で立体を作るので、
    A が今の部材から決め直すと、固定した柱の隣の基礎梁で A と B が食い違う（2026-11-14 壁打ち）
    """
    if settings is None:
        settings = await _settings(db, project_id)
    setting = resolve_lowest_column_setting(settings)
    frozen: set = set()
    members = await load_placement(db, project_id, frozen)
    _base, _groups, decisions, choices = decide_with_answers(members, setting, settings)
    held = sorted(member_id for member_id in decisions if member_id in frozen) if frozen_as_recorded else []
    if held:
        rows = (await db.execute(_STORED_DECISIONS, {"pid": str(project_id), "ctype": LOWEST_COLUMN_REASON_TYPE,
                                                     "ids": held})).all()
        stored = {str(row.member_id): stored_decision(str(row.member_id), row.input_values) for row in rows}
        for member_id in held:
            if stored.get(member_id) is not None:
                decisions[member_id] = stored[member_id]
            else:
                decisions.pop(member_id, None)
    return decisions, setting, choices


def _level(value: float) -> str:
    return f"{value:+.3f}m"


# 基礎柱の下端の決まり方（区分の行の文・2026-11-14 壁打ち: 「〜なので、〜まで」と理由と行き先を 1 文で）
_FOUNDATION_WORDS = {
    "footing": "独立基礎があるので、独立基礎の上面まで",
    "mat": "べた基礎（答えた底盤）なので、柱に接する基礎梁の一番低い下端まで",
    "no_foundation": "基礎が入力に無いので、柱に接する基礎梁の一番低い下端まで",
}


def reason_text(decision: ColumnDecision, volumes: dict | None = None) -> str:
    """根拠の行の文（計算詳細に出る）。1 行目は決めの理由、その下に区分（最下階の柱の延びた分・基礎柱）ごとの行を
    高さとコンクリートつきで並べる（2026-11-14 壁打ち: 区分ごとの行に分ける）。区分の型枠は形の計算の後に決まるので、
    計算詳細の画面が同じ柱の formwork_b の根拠（column_zones）から添える。行の区切りは改行の文字"""
    volumes = volumes or {}
    lines = [decision.reason]
    if decision.extension > 1e-9:
        volume = volumes.get("lowest_column_extension")
        lines.append(f"最下階の柱: 下端 {_level(decision.original_bottom)} → {_level(decision.bottom)}"
                     f"（{decision.extension:.3f}m 延ばした"
                     + (f"・コンクリート {float(volume):.3f}m³" if volume is not None else "") + "）")
    foundation = decision.foundation_column
    if foundation is not None:
        volume = volumes.get("foundation_column")
        lines.append(f"基礎柱: {_level(foundation.top)} → {_level(foundation.bottom)}"
                     f"（{foundation.top - foundation.bottom:.3f}m・{_FOUNDATION_WORDS.get(foundation.state, foundation.reason)}"
                     + (f"・コンクリート {float(volume):.3f}m³" if volume is not None else "") + "）")
    return "\n".join(lines)


def _fit(text_value: str, limit: int = 500) -> str:
    """根拠の文の列（500 字）に収める。超える時は行の途中で切らず、入る行までにして省いた事を書く（2026-11-14 レビュー）"""
    if len(text_value) <= limit:
        return text_value
    mark = "\n（以下は根拠の行の input_values）"
    lines, kept = text_value.split("\n"), []
    for line in lines:
        if len("\n".join(kept + [line])) + len(mark) > limit:
            break
        kept.append(line)
    return ("\n".join(kept) + mark) if kept else text_value[:limit]


def decision_values(decision: ColumnDecision, setting: str, choice, volumes: dict | None = None) -> dict:
    """根拠の行の input_values（版つき）"""
    foundation = decision.foundation_column
    volumes = volumes or {}
    return {
        "version": LOWEST_COLUMN_REASON_VERSION,
        "setting": setting,
        "choice": sorted(choice) if isinstance(choice, (set, frozenset, list, tuple)) else choice,
        "kind": decision.kind,
        "state": decision.state,
        "original_bottom": round(decision.original_bottom, 4),
        "bottom": round(decision.bottom, 4),
        "solid_bottom": round(decision.solid_bottom, 4),
        "extension_m": round(decision.extension, 4),
        "reason": decision.reason,
        "question": decision.question,
        "foundation_column": None if foundation is None else {
            "top": round(foundation.top, 4), "bottom": round(foundation.bottom, 4),
            "height_m": round(foundation.top - foundation.bottom, 4), "state": foundation.state,
            "reason": foundation.reason, "question": foundation.question,
            "volume_m3": volumes.get("foundation_column"),
        },
        "extension_volume_m3": volumes.get("lowest_column_extension"),
        # 底盤（答えた床板）と柱の両方に入る体積（基準 第4編第2章第2節2(1)4)①「柱との取合部分の底盤の欠除はない」）。
        # 元請の体積と比べる時に、同じ前提かを見分ける材料（壁打ち 16:5x）
        "base_slab_overlap_m3": volumes.get("base_slab_overlap"),
    }


# 人が数量を固定した部材（ロック・承認）の根拠は書き直さない（tests/test_mlit_contacts.py の守り）。
# その柱の立体は、固定する前の決めの行（あれば）のまま作る
_DELETE_REASONS = text("""
    DELETE FROM calculation_reasons r USING members m
    WHERE r.project_id = :pid AND r.calculation_type = :ctype AND r.member_id = m.id
      AND COALESCE(m.is_locked, false) = false AND COALESCE(m.is_locked_by_approval, false) = false
""")
_INSERT_REASON = text("""
    INSERT INTO calculation_reasons (id, project_id, member_id, calculation_type, rule_applied,
                                     input_values, output_value, reasoning)
    VALUES (:id, :pid, :mid, :ctype, :rule, CAST(:values AS jsonb), :output, :reasoning)
""")


async def record_column_decisions(db: AsyncSession, project_id: UUID) -> dict[str, ColumnDecision]:
    """全部の柱の決めを作り直し、根拠の行（lowest_column）を書き替える。commit はしない（呼び出し側の取引に入る）"""
    settings = await _settings(db, project_id)
    setting = resolve_lowest_column_setting(settings)
    column_through = resolve_foundation_beam_column(settings) == FOUNDATION_BEAM_COLUMN_THROUGH
    frozen: set = set()
    members = await load_placement(db, project_id, frozen)
    _base, _groups, decisions, choices = decide_with_answers(members, setting, settings)
    by_id = {m.id: m for m in members}
    await db.execute(_DELETE_REASONS, {"pid": str(project_id), "ctype": LOWEST_COLUMN_REASON_TYPE})
    rows = []
    for member_id, decision in sorted(decisions.items()):
        if member_id in frozen:
            continue
        volumes = zone_volumes(decision, by_id[member_id], members, column_through)
        values = decision_values(decision, setting, choices.get(member_id), volumes)
        rows.append({
            "id": str(uuid.uuid4()), "pid": str(project_id), "mid": member_id,
            "ctype": LOWEST_COLUMN_REASON_TYPE, "rule": LOWEST_COLUMN_RULE,
            "values": json.dumps(values, ensure_ascii=False),
            "output": round(decision.original_bottom - decision.solid_bottom, 4),
            "reasoning": _fit(reason_text(decision, volumes)),
        })
    if rows:
        await db.execute(_INSERT_REASON, rows)
    return decisions


async def watch_groups(db: AsyncSession, project_id: UUID, settings: dict | None) -> dict:
    """見張りの問いのまとまり（答えを当てる前の決めから作る・決めは 1 回だけ。答えを当てた決めは見張りに要らない）"""
    from src.services.watches.lowest_columns import group_columns

    members = await load_placement(db, project_id)
    return group_columns(decide_columns(members, resolve_lowest_column_setting(settings), {}), members)
