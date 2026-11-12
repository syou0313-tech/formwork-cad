"""見張りを案件の DB から流す入口（読み取りだけ・AI を使わない・計画の追記 9）。

部材と階を軽い読み出しで取り、見張り（純関数）に渡し、人の答えを重ねて返す。数量の列は書き換えない。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .core import summarize, thresholds_from
from .floor_coverage import floor_coverage
from .import_discards import discard_findings, saved_entries

_MEMBERS = text("""
    SELECT m.id::text AS id, m.floor_id::text AS floor_id, m.type, m.name, m.width, m.depth, m.height,
           m.pos_x, m.pos_y, m.pos_z, m.bottom_face_policy, m.is_locked,
           m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume
    FROM members m JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
""")
_FLOORS = text("SELECT id::text AS id, name, elevation FROM floors WHERE project_id = :pid")
logger = logging.getLogger(__name__)


async def load_inputs(db: AsyncSession, project_id) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    # 採用値の決め方は帳票と同じ（quantity_read_service.adopt）。帳票の読み出しが見張りを呼ぶので、ここで読み込む
    from src.services.quantity_read_service import adopt

    members = []
    for row in (await db.execute(_MEMBERS, {"pid": project_id})).fetchall():
        area, _volume, _source = adopt(row)
        members.append({**dict(row._mapping), "adopted": area})
    floors = [dict(row._mapping) for row in (await db.execute(_FLOORS, {"pid": project_id})).fetchall()]
    return members, floors


async def run_watches(db: AsyncSession, project) -> dict[str, Any]:
    """案件の見張りの結果（疑い・確かめた項目・合計・見積条件の文）。

    見張りが失敗しても、積算準備・承認・帳票は止めない。失敗は error と確かめた項目に残す（黙って捨てない）
    """
    settings = project.settings or {}
    thresholds = thresholds_from(settings)
    members, floors = await load_inputs(db, project.id)
    try:
        from src.services.unplaced_labels import saved_dismissed

        found, discard_checks, explained, notes = discard_findings(
            saved_entries(settings), floors, members, saved_dismissed(settings))
        coverage, coverage_checks = floor_coverage(members, floors, thresholds, explained, notes)
        return summarize(coverage + found, coverage_checks + discard_checks, settings, thresholds)
    except Exception as exc:  # noqa: BLE001 — 見張りの不具合で業務の画面と帳票を止めない
        logger.exception("見張りを流せませんでした: project=%s", project.id)
        result = summarize([], [dict(watch="watch", label="見張り", target="案件全体", result="skipped",
                                     detail=f"見張りを流せませんでした（{type(exc).__name__}）。開発に知らせてください")],
                           settings, thresholds)
        result["error"] = type(exc).__name__
        return result
