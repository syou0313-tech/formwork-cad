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
# 高さ 0 の柱（未計算の候補）も下端は読む（立体は作られないが、見張りの問いには使う）
_PLACEMENT_ROWS = text("""
    SELECT m.id, m.type, m.name, f.name AS floor_name,
           ROUND(COALESCE(f.elevation, 0)::numeric, 3)::float AS elevation,
           m.pos_x, m.pos_y, m.width, m.depth,
           (ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
            - GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001) / 2.0)::float AS z0,
           (ROUND(COALESCE(m.pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(f.elevation, 0)::numeric, 3)
            + GREATEST(ROUND(COALESCE(m.height, 3.0)::numeric, 3), 0.001) / 2.0)::float AS z1,
           m.bottom_face_policy, m.properties,
           (COALESCE(m.is_locked, false) OR COALESCE(m.is_locked_by_approval, false)) AS is_frozen
    FROM members m JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
      AND m.type = ANY(:types)
      AND m.pos_x IS NOT NULL AND m.pos_y IS NOT NULL AND m.pos_z IS NOT NULL
      AND m.width > 0 AND m.depth > 0 AND m.height >= 0
    ORDER BY m.id
""")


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
        members.append(PlacementMember(
            id=member_id, type=row["type"], name=row["name"] or "", floor_name=row["floor_name"] or "",
            floor_elevation=float(row["elevation"]),
            x0=float(row["pos_x"]) - half_w, x1=float(row["pos_x"]) + half_w,
            y0=float(row["pos_y"]) - half_d, y1=float(row["pos_y"]) + half_d, z0=z0, z1=z1,
            bottom_face_policy=row["bottom_face_policy"],
            is_upstand=watch_fill.get("part") == "upstand",
            is_base_candidate=member_id in candidate_ids))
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


async def project_decisions(db: AsyncSession, project_id: UUID, settings: dict | None = None
                            ) -> tuple[dict[str, ColumnDecision], str, dict[str, str]]:
    """案件の柱ごとの決め（見張りの答えを当てた後）・案件の設定の値・柱ごとの答え（DB に書かない）"""
    if settings is None:
        settings = await _settings(db, project_id)
    setting = resolve_lowest_column_setting(settings)
    members = await load_placement(db, project_id)
    _base, _groups, decisions, choices = decide_with_answers(members, setting, settings)
    return decisions, setting, choices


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
        foundation = decision.foundation_column
        text_parts = [decision.reason]
        if foundation is not None:
            text_parts.append(f"基礎柱: {foundation.reason}")
        rows.append({
            "id": str(uuid.uuid4()), "pid": str(project_id), "mid": member_id,
            "ctype": LOWEST_COLUMN_REASON_TYPE, "rule": LOWEST_COLUMN_RULE,
            "values": json.dumps(values, ensure_ascii=False),
            "output": round(decision.original_bottom - decision.solid_bottom, 4),
            "reasoning": "・".join(text_parts)[:500],
        })
    if rows:
        await db.execute(_INSERT_REASON, rows)
    return decisions


async def watch_groups(db: AsyncSession, project_id: UUID, settings: dict | None) -> dict:
    """見張りの問いのまとまり（答えを当てる前の決めから作る・決めは 1 回だけ。答えを当てた決めは見張りに要らない）"""
    from src.services.watches.lowest_columns import group_columns

    members = await load_placement(db, project_id)
    return group_columns(decide_columns(members, resolve_lowest_column_setting(settings), {}), members)
