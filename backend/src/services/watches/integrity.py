"""整合性検証のボタンの結果（2026-11-28・優先表 順 0 の ④・決定 15）。

旧版のボタンは、梁の支えを自前の SQL で数え（内部結合のため何にも触れない梁は数えず、基礎梁も見ない）、API は
{"validated": 件数} を返し、画面は isolated_count を読んでいた。支えの無い梁があっても常に「全ての部材が正常です」と出た。

今は見張り「つながり」（梁の両端・柱の上下）と「大梁・基礎梁の架かり方」（通り芯の上で支えから支えへ架かるか）の結果を
返す。見張りは数量の列を書き換えない。疑いの答え方は見張りの画面（同じ疑い・同じ指紋）で行う。
見張りを流せなかった時は not_checked に名前を出し、画面は「正常」と言わない（確かめられなかった事を正常に置き換えない）。

旧版が members.integrity_status に付けた「Insufficient supports」の印（判定に穴があり、今の見張りと食い違う）は、
この案件の書き換えてよい部材から外す。ほかの理由の印は触らない。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.queries import spatial_queries as sq
from src.services.watches.service import run_watches

WATCHES = ("connectivity", "beam_framing")
CHECK_WATCHES = frozenset({"connectivity", "connectivity_beams", "connectivity_columns", "beam_framing"})
OLD_MARK = "Insufficient supports"

_CLEAR_OLD_MARKS = text(f"""
    UPDATE members m
    SET integrity_status = 'VALID', integrity_message = NULL
    FROM floors f
    WHERE m.floor_id = f.id
      AND f.project_id = CAST(:pid AS uuid)
      AND m.integrity_message = :mark
      AND {sq.MEMBER_WRITABLE_PREDICATE_M}
""")


def integrity_summary(result: dict[str, Any]) -> dict[str, Any]:
    """見張りの結果（run_watches）から、つながりと架かり方の疑い・確かめた項目・流せなかった見張りを抜き出す"""
    items = [{key: row.get(key) for key in ("key", "kind", "title", "evidence", "state", "resolved", "handling", "question")}
             for row in result.get("suspicions") or [] if row.get("kind") in WATCHES]
    checks = [{key: check.get(key) for key in ("watch", "label", "target", "result", "detail")}
              for check in result.get("checks") or [] if check.get("watch") in CHECK_WATCHES]
    failed = [f for f in result.get("failed_watches") or [] if f.get("watch") in WATCHES or f.get("watch") == "watch"]
    return {
        "items": items,
        "open": sum(1 for item in items if not item["resolved"]),
        "total": len(items),
        "checks": checks,
        "not_checked": [{"watch": f.get("watch"), "label": f.get("label"), "error": f.get("error"),
                         "skipped_by": f.get("skipped_by")} for f in failed],
    }


async def check_integrity(db: AsyncSession, project) -> dict[str, Any]:
    """見張りを流して要約を返し、旧版のボタンの印をこの案件から外す（承認済みの案件は入口の API が 409 で止める）"""
    summary = integrity_summary(await run_watches(db, project))
    cleared = await db.execute(_CLEAR_OLD_MARKS, {"pid": str(project.id), "mark": OLD_MARK})
    await db.commit()
    summary["cleared_old_marks"] = cleared.rowcount
    return summary
