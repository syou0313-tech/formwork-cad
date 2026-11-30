"""計算の入口で、図ごとの読みの壁の厚さを部材の値へ渡す（板 T-M0 の (2) の残りと (3)・2026-12-01・判断表 ER-DRW-44）。

決まりは `reading/figure_values.py` の plan_fill（DB を読まない）。ここは案件の壁を読み、決まりどおりに直して flush する
（取引は閉じない。呼び手は計算の入口 run_full_pipeline）。底盤の既定（base_slab_defaults）と同じ置き場。

- 渡した時: 部材の厚さの列・平面の形（芯は変えない箱）・値の契約（properties.value_contract の項目）を図の値にし、
  前の値を properties の FILL_KEY に残す（人の画面の「値の出どころ」は value_sources が図の候補を並べる）。
  平面の形が厚さの箱でない部材（人が形を描いた等）は渡さない（形と値が食い違うため・数は skipped_shape）。
- 食い違い: ai_extracted の FIGURE_EVIDENCE_KEY に読みを置く（無くなれば外す）。確かめと T-X0 の保留は今の仕組みが扱う。
- 承認済みの案件・固定した部材は変えない。
"""
from __future__ import annotations

import logging
import math
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.reading import figure_values as fv
from src.services.value_contract import CONTRACT_VERSION, VALUE_CONTRACT_KEY

logger = logging.getLogger(__name__)

FILL_KEY = "figure_value_fill"      # properties の鍵（渡す前の値と使った決まり）
APPROVED_STATUS = "approved"
_BOX_TOLERANCE_M = 0.001


def _box_bounds(member) -> tuple[float, float, float, float] | None:
    """今の厚さ・長さで芯を中心にした箱の範囲（値が無ければ None）"""
    try:
        x, y = float(member.pos_x), float(member.pos_y)
        width, depth = float(member.width), float(member.depth)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, width, depth)) or width <= 0 or depth <= 0:
        return None
    return x - width / 2, y - depth / 2, x + width / 2, y + depth / 2


def _shape_is_box(member) -> bool:
    """平面の形を厚さの箱に作り直してよいか（無い・線だけ・今の幅と奥行の芯を中心にした軸に沿う箱の時は真）"""
    if member.geometry is None:
        return True
    from geoalchemy2.shape import to_shape

    try:
        shape = to_shape(member.geometry)
    except Exception:  # noqa: BLE001 — 読めない形は作り直さない
        return False
    if shape.is_empty or shape.area <= 1e-12:
        return True     # 厚さの無い線・点の形（厚さが無いまま置いた壁）は箱に作り直してよい
    expected = _box_bounds(member)
    if expected is None:
        return False
    if abs(shape.area - shape.envelope.area) > 1e-9:
        return False
    return all(abs(a - b) <= _BOX_TOLERANCE_M for a, b in zip(shape.bounds, expected))


async def apply_figure_values(db: AsyncSession, project_id: UUID | str) -> dict[str, Any]:
    """案件の壁に図の厚さを渡し、食い違いを確かめに回す。戻り値は数の要約（``changed`` が真なら部材を変えた）"""
    from geoalchemy2 import WKTElement
    from shapely.geometry import box

    from src.db.models import Floor, Member, Project
    from src.services.import_value_contract import stored_contract

    pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
    project = (await db.execute(select(Project.settings).where(Project.id == pid))).one_or_none()
    empty = {"changed": False, "filled": 0, "conflicts": 0, "cleared": 0, "skipped_shape": 0}
    if project is None:
        return {"status": "no_project", **empty}
    settings = project.settings or {}
    if settings.get("status") == APPROVED_STATUS:
        return {"status": "approved", **empty}
    index = fv.figure_values(settings)
    members = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == pid, Member.type.in_(fv.WALL_TYPES),
               func.coalesce(Member.is_deleted, False).is_(False))
        .with_for_update(of=Member))).scalars().all()
    summary = {"status": "ok", **empty}
    for member in members:
        ai = dict(member.ai_extracted) if isinstance(member.ai_extracted, dict) else {}
        properties = dict(member.properties) if isinstance(member.properties, dict) else {}
        kind = str(getattr(member.type, "value", member.type))
        view = {"type": kind, "direction": getattr(member, "direction", None), "ai": ai,
                "floor_id": str(member.floor_id), "width": member.width, "depth": member.depth,
                "locked": bool(member.is_locked) or bool(member.is_locked_by_approval)}
        plan = (fv.plan_fill(view, index, {field: stored_contract(properties, field) for field in ("width", "depth")})
                if index else {"fill": {}, "conflicts": {}})
        if plan["fill"]:
            if not _shape_is_box(member):
                summary["skipped_shape"] += 1
            else:
                record = dict(properties.get(FILL_KEY) or {}) if isinstance(properties.get(FILL_KEY), dict) else {}
                saved = properties.get(VALUE_CONTRACT_KEY) if isinstance(properties.get(VALUE_CONTRACT_KEY), dict) else {}
                contracts = dict(saved.get("fields") or {}) if saved.get("version") == CONTRACT_VERSION else {}
                for field, contract in plan["fill"].items():
                    record[field] = {"previous": getattr(member, field), "rule": fv.FILL_RULE}
                    setattr(member, field, float(contract["value"]))
                    contracts[field] = contract
                bounds = _box_bounds(member)
                if bounds is not None:
                    member.geometry = WKTElement(box(*bounds).wkt, srid=0)
                properties[FILL_KEY] = record
                properties[VALUE_CONTRACT_KEY] = {**saved, "version": CONTRACT_VERSION, "fields": contracts}
                member.properties = properties
                summary["filled"] += 1
                summary["changed"] = True
        evidence = fv.conflict_evidence(plan["conflicts"])
        if evidence is not None:
            if ai.get(fv.FIGURE_EVIDENCE_KEY) != evidence:
                member.ai_extracted = {**ai, fv.FIGURE_EVIDENCE_KEY: evidence}
                summary["changed"] = True
            summary["conflicts"] += 1
        elif fv.FIGURE_EVIDENCE_KEY in ai:
            member.ai_extracted = {key: value for key, value in ai.items() if key != fv.FIGURE_EVIDENCE_KEY}
            summary["cleared"] += 1
            summary["changed"] = True
    if summary["changed"]:
        await db.flush()
    if summary["filled"] or summary["conflicts"]:
        logger.info("図ごとの読みの壁の厚さ: 渡した %s・食い違い %s", summary["filled"], summary["conflicts"])
    return summary
