"""Aggregate-only diagnosis of the existing JWW validation project; never recalculate.

Run on stdin inside the configured backend container. PostgreSQL enforces a
read-only, repeatable-read transaction. No account, secret, UUID or member name
is printed. A non-ready quantity state is a finding, not a failed diagnosis.
"""
from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.session import engine
from src.services.quantity_read_service import QuantityReadService

VALIDATION_ID = "jww-manual-2026-08-26-foundation-column-ground-beam-v2"


async def diagnose() -> dict:
    engine.echo = False
    async with AsyncSession(engine) as db:
        await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        await db.execute(text("SET LOCAL statement_timeout = '20s'"))
        transaction = {
            "read_only": await db.scalar(text("SHOW transaction_read_only")),
            "isolation": await db.scalar(text("SHOW transaction_isolation")),
        }
        if transaction != {"read_only": "on", "isolation": "repeatable read"}:
            raise RuntimeError("read_only_transaction_not_verified")
        projects = (await db.execute(text("""
            SELECT id, settings->>'status' AS approval_status,
                   calculation_stale_at,
                   calculation_stale_reason = '階高の変更' AS floor_height_changed
            FROM projects
            WHERE settings->'jww_manual_validation'->>'validation_id' = :validation_id
        """), {"validation_id": VALIDATION_ID})).mappings().all()
        if len(projects) != 1:
            return {"diagnosis_completed": False, "reason": "target_not_unique",
                    "candidate_count": len(projects), "transaction": transaction}
        project = projects[0]
        parameters = {"pid": project["id"]}
        stale = project["calculation_stale_at"] is not None
        bottom = await QuantityReadService.read_bottom_formwork(db, project["id"], stale=stale)
        types = Counter()
        issues = Counter()
        for row in bottom["rows"]:
            types[row["member_type"]] += 1
            for reason in row["bottom_formwork"]["reason_codes"]:
                issues[(row["member_type"], reason)] += 1
        members = (await db.execute(text("""
            SELECT count(*) AS count,
                   count(*) FILTER (WHERE m.is_locked) AS manual_locked,
                   count(*) FILTER (WHERE m.is_locked_by_approval) AS approval_locked,
                   count(*) FILTER (WHERE m.formwork_area IS NULL) AS missing_formula_a,
                   count(*) FILTER (WHERE m.formwork_area_sfcgal IS NULL) AS missing_geometry_b,
                   sum(m.formwork_area) AS formula_a_area_m2,
                   sum(m.concrete_volume) AS concrete_volume_m3
            FROM members m JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
        """), parameters)).mappings().one()
        reasons = (await db.execute(text("""
            SELECT cr.calculation_type, count(*) AS reason_count,
                   count(*) FILTER (WHERE cr.input_values->'bottom_formwork' IS NOT NULL
                     AND cr.input_values->'bottom_formwork' != 'null'::jsonb) AS with_bottom,
                   min(cr.created_at) AS first_at_utc,
                   max(cr.created_at) AS last_at_utc
            FROM calculation_reasons cr
            JOIN members m ON m.id = cr.member_id
            JOIN floors f ON f.id = m.floor_id
            WHERE cr.project_id = :pid AND f.project_id = :pid
              AND COALESCE(m.is_deleted, false) = false
              AND cr.calculation_type IN ('formwork', 'formwork_b')
            GROUP BY cr.calculation_type ORDER BY cr.calculation_type
        """), parameters)).mappings().all()
        latest = (await db.execute(text("""
            WITH latest AS (
                SELECT DISTINCT ON (cr.member_id, cr.calculation_type)
                       cr.member_id, cr.calculation_type, cr.created_at,
                       cr.input_values->'bottom_formwork' AS bottom
                FROM calculation_reasons cr
                JOIN members m ON m.id = cr.member_id
                JOIN floors f ON f.id = m.floor_id
                WHERE cr.project_id = :pid AND f.project_id = :pid
                  AND COALESCE(m.is_deleted, false) = false
                  AND cr.calculation_type IN ('formwork', 'formwork_b')
                ORDER BY cr.member_id, cr.calculation_type, cr.created_at DESC, cr.id DESC
            )
            SELECT calculation_type, count(*) AS member_count,
                   count(*) FILTER (WHERE bottom IS NULL OR bottom = 'null'::jsonb) AS missing_bottom,
                   min(created_at) AS first_at_utc, max(created_at) AS last_at_utc
            FROM latest GROUP BY calculation_type ORDER BY calculation_type
        """), parameters)).mappings().all()
        history = (await db.execute(text("""
            SELECT count(*) AS count, max(created_at) AS last_at_utc
            FROM calculation_histories WHERE project_id = :pid
        """), parameters)).mappings().one()
        result = {
            "diagnosis_completed": True,
            "observed_at_utc": datetime.now(timezone.utc).isoformat(),
            "transaction": transaction,
            "project": {
                "approved": project["approval_status"] == "approved",
                "stale": stale,
                "stale_at_utc": project["calculation_stale_at"],
                "stale_reason": "floor_height_changed" if project["floor_height_changed"] else "other_or_none",
            },
            "members": dict(members), "types": dict(types),
            "bottom_summary": bottom["summary"],
            "issues_by_type": [{"type": kind, "reason": reason, "count": count}
                               for (kind, reason), count in sorted(issues.items())],
            "all_saved_reasons": [dict(row) for row in reasons],
            "latest_saved_reasons": [dict(row) for row in latest],
            "calculation_history": dict(history),
            "mutations_performed": False,
        }
        await db.rollback()
        return result


async def main() -> int:
    try:
        result = await diagnose()
    except Exception:
        # Driver errors can contain connection details or SQL parameters.
        result = {"diagnosis_completed": False, "reason": "read_only_diagnosis_failed"}
    finally:
        await engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result["diagnosis_completed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
