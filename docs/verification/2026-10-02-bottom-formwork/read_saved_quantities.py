"""実JWW検証案件の保存数量を照合する。再計算・API送信・DB書込をしない。

backend依存が使える環境で、リポジトリ全体を見せて実行する。
出力は集計値のみ。旧案件の下面根拠欠損は未確定として報告する。
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from src.db.models import Project
from src.db.session import engine
from src.services.calculation_staleness import stale_export_warning
from src.services.quantity_read_service import QuantityReadService
from src.utils.jis_round import jis_round
from scripts.quantity_snapshot import fetch_quantities, total_adopted_area


async def main() -> int:
    previous = ROOT / "docs/verification/2026-08-26-jww-manual-validation"
    ground_path = previous / "ground-truth.json"
    ground = json.loads(ground_path.read_text())
    spec = importlib.util.spec_from_file_location("jww_reference", previous / "inject_and_validate.py")
    assert spec is not None and spec.loader is not None
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    expected = reference.expected_formula_members(
        ground, reference.current_member_specs(ground, UUID(int=0)))
    engine.echo = False
    async with AsyncSession(engine) as db:
        # PostgreSQL自身に書込を拒否させる。全読取は同じsnapshot内。
        await db.execute(text("SET TRANSACTION READ ONLY"))
        projects = (await db.execute(select(Project).where(
            Project.settings["jww_manual_validation"]["validation_id"].astext
            == reference.VALIDATION_ID))).scalars().all()
        if len(projects) != 1:
            print(json.dumps({"passed": False, "reason": "reference_project_not_unique",
                              "candidate_count": len(projects)}))
            return 1
        project = projects[0]
        metadata = (project.settings or {}).get("jww_manual_validation", {})
        metadata_matches = (
            metadata.get("source_sha256") == ground["source"]["sha256"]
            and metadata.get("ground_truth_schema_version") == ground["schema_version"]
            and project.quantity_basis == reference.QUANTITY_BASIS
        )
        stored = await QuantityReadService.read_project_quantities(db, project.id)
        snapshot = await fetch_quantities(db, project.id)
        stale = bool(stale_export_warning(project))
        bottom = await QuantityReadService.read_bottom_formwork(db, project.id, stale=stale)
        rows = stored["results"]
        actual = {row["member_name"]: row for row in rows}
        stored_a = {row.name: row.formwork_area for row in snapshot}
        names_match = len(actual) == len(rows) and set(actual) == set(expected)
        mismatch_count = sum(
            jis_round(actual[name]["net_area"] - value["formwork_area"], 2) != 0
            or jis_round(actual[name]["concrete_volume"] - value["concrete_volume"], 3) != 0
            or stored_a.get(name) is None
            or jis_round(stored_a[name] - value["formwork_area"], 2) != 0
            for name, value in expected.items() if name in actual)
        adopted = {row.member_id: row.adopted_area for row in snapshot}
        read_paths_match = len(adopted) == len(rows) and all(
            adopted.get(row["member_id"]) == row["adopted_area"] for row in rows)
        passed = metadata_matches and names_match and mismatch_count == 0 and read_paths_match and not stale
        result = {
            "passed": passed, "db_transaction": "read_only_repeatable_read",
            "ground_truth_sha256": hashlib.sha256(ground_path.read_bytes()).hexdigest(),
            "member_count": len(rows), "types": dict(Counter(row["member_type"] for row in rows)),
            "reference_member_set_matches": names_match,
            "reference_metadata_matches": metadata_matches,
            "formula_a_mismatch_count": mismatch_count,
            "formula_a_area_m2": jis_round(sum(row["net_area"] for row in rows), 2),
            "concrete_volume_m3": jis_round(sum(row["concrete_volume"] for row in rows), 3),
            "adopted_area_m2": total_adopted_area(snapshot),
            "independent_read_paths_match": read_paths_match, "stale": stale,
            "bottom_summary": bottom["summary"],
            "bottom_reason_counts": dict(Counter(code for row in bottom["rows"]
                for code in row["bottom_formwork"]["reason_codes"])),
            "not_claimed": ["actual_construction_net", "bottom_area_accuracy_without_saved_breakdown",
                            "live_ai_extraction_accuracy"],
        }
        await db.rollback()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    await engine.dispose()
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
