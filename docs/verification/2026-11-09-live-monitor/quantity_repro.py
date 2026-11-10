"""Offline reproductions of current functions; never connects to a database.

AST loads the exact current function bodies. Pure validation/rounding modules are
loaded from source without importing database configuration or credentials.
FakeDB explicitly mirrors the SQL SELECT projection; this is not an API test.
Input snapshots and optional detailed output must remain outside the repository.
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import importlib.util
import json
import math
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from uuid import UUID

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "backend/src"


def load_pure(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def pure_dependencies():
    # Installing package shells avoids execution of package-level imports.
    for name, path in (("src", SRC), ("src.services", SRC / "services"), ("src.utils", SRC / "utils")):
        package = ModuleType(name)
        package.__path__ = [str(path)]
        sys.modules[name] = package
    requirements = load_pure("src.services.member_input_requirements", SRC / "services/member_input_requirements.py")
    load_pure("src.services.member_input_review", SRC / "services/member_input_review.py")
    load_pure("src.services.quantity_validation", SRC / "services/quantity_validation.py")
    constants = load_pure("src.services.calculation_constants", SRC / "services/calculation_constants.py")
    rounding = load_pure("src.utils.jis_round", SRC / "utils/jis_round.py")
    return requirements, constants, rounding


class SelectText:
    def __init__(self, sql):
        self.sql = sql

    def bindparams(self, *args, **kwargs):
        return self


def rounding_repro(rounding):
    source = ast.parse((SRC / "services/estimation_service.py").read_text())
    fn = next(n for n in source.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "build_summary")

    class EmptyDB:
        async def execute(self, *args, **kwargs):
            return SimpleNamespace(fetchone=lambda: SimpleNamespace(settings={}))

    class EmptyAux:
        @staticmethod
        async def get_overrides(*args):
            return {}

        @staticmethod
        def calculate(*args):
            return []

    namespace = {
        "AsyncSession": object, "UUID": UUID, "SPECIAL_TYPES": (), "SPECIAL_LABELS": {},
        "build_breakdown_rows": lambda *a, **k: [], "rollup_classification": lambda *a: [],
        "build_breakdown_context": lambda *a: {}, "AuxiliaryItemsService": EmptyAux,
        "jis_round": rounding.jis_round, "_horizontal_length": lambda m: max(m.width, m.depth),
        "text": SelectText,
    }
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<current build_summary body>", "exec"), namespace)
    row = SimpleNamespace(id="synthetic-member", type="COL", width=.1, depth=.1, is_deleted=False)
    result = asyncio.run(namespace["build_summary"](
        EmptyDB(), UUID(int=1), [row], {row.id: row},
        [SimpleNamespace(member_id=row.id, member_type="COL")],
        {row.id: (.04, .001, "geometry_b")},
    ))
    expected = .001  # Independent sum of the single supplied member's volume.
    return {
        "kind": "current_function_with_stubbed_nonquantity_dependencies",
        "independent_expected_type_volume": expected,
        "actual_by_type_volume": result["by_type"]["COL"]["concrete"],
        "actual_total_volume": result["total_concrete"],
        "reproduced": result["by_type"]["COL"]["concrete"] != expected and result["total_concrete"] == expected,
    }


class SnapshotDB:
    """Explicit SELECT projection, not an implementation of a SQL database."""
    def __init__(self, snapshot, hybrid_types):
        self.calls = 0
        self.snapshot = snapshot
        self.hybrid_types = set(hybrid_types)

    async def execute(self, statement, params):
        self.calls += 1
        sql = statement.sql
        assert sql.lstrip().startswith("SELECT")
        assert "COALESCE(m.concrete_volume, 0.0) as concrete_volume" in sql
        latest = {}
        for reason in sorted(self.snapshot["reasons"], key=lambda r: (r.get("created_at", ""), r.get("id", ""))):
            if reason["calculation_type"] in ("formwork", "error"):
                latest[(reason["member_id"], "a")] = reason
            if reason["calculation_type"] == "formwork_b_error":
                latest[(reason["member_id"], "b_error")] = reason
        floors = {f["id"]: f for f in self.snapshot["floors"]}
        project = self.snapshot["project"]
        rows = []
        for member in self.snapshot["members"]:
            if member.get("is_deleted"):
                continue
            mid = member["id"]
            values = dict(member)
            area = member.get("formwork_area")
            source = "estimation_a"
            if member.get("is_locked"):
                source = "locked"
            elif member["type"] in self.hybrid_types:
                if member.get("formwork_area_sfcgal") is not None:
                    area, source = member["formwork_area_sfcgal"], "geometry_b"
            a = latest.get((mid, "a"), {})
            b_error = latest.get((mid, "b_error"), {})
            values.update({
                "floor_name": floors[member["floor_id"]]["name"],
                "quantity_basis": project["quantity_basis"],
                "calculation_stale_at": project.get("calculation_stale_at"),
                "a_reason_type": a.get("calculation_type"), "a_reason": a.get("reasoning"),
                "b_error_reason": b_error.get("reasoning"), "geometry_wkt": member.get("geometry_wkt"),
                "formwork_type": member.get("formwork_type"), "location_type": member.get("location_type"),
                "formwork_area": area, "area_source": source,
                "concrete_volume": member.get("concrete_volume") if member.get("concrete_volume") is not None else 0.,
            })
            row = SimpleNamespace(**values)
            row._mapping = values
            rows.append(row)
        return SimpleNamespace(fetchall=lambda: rows)


def missing_volume_repro(snapshot, requirements, constants, rounding):
    source = ast.parse((SRC / "services/calculation_service.py").read_text())
    cls = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == "CalculationService")
    fn = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "calculate_project_formwork")
    # Keep the exact method body and decorator; discard unrelated class methods.
    cls.body = [fn]
    namespace = {
        "__package__": "src.services", "AsyncSession": object, "UUID": UUID, "math": math,
        "text": SelectText, "bindparam": lambda *a, **k: None,
        "HYBRID_B_TYPES": constants.HYBRID_B_TYPES,
        "missing_required_dimensions": requirements.missing_required_dimensions,
        "dimension_issue_message": requirements.dimension_issue_message,
        "calculation_completion": requirements.calculation_completion,
        "jis_round": rounding.jis_round,
    }
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "<current CalculationService method body>", "exec"), namespace)
    database = SnapshotDB(snapshot, constants.HYBRID_B_TYPES)
    result = asyncio.run(namespace["CalculationService"].calculate_project_formwork(
        database, UUID(snapshot["project"]["id"]), save_history=False,
    ))
    missing = {m["id"] for m in snapshot["members"] if m.get("concrete_volume") is None}
    affected = [d for d in result["details"] if d["id"] in missing and d["calculation_status"] == "calculated"]
    summary = {
        "kind": "offline_FakeDB_SQL_projection_not_actual_API",
        "actual_function": "CalculationService.calculate_project_formwork(save_history=False)",
        "database_select_calls": database.calls, "database_writes": 0,
        "member_count": len(result["details"]), "stored_volume_missing_count": len(missing),
        "calculated_count": sum(d["calculation_status"] == "calculated" for d in result["details"]),
        "excluded_count": sum(d["calculation_status"] == "excluded" for d in result["details"]),
        "missing_volume_reported_as_calculated_zero_count": sum(d["concrete_volume"] == 0 for d in affected),
        "missing_volume_reported_as_calculated_zero_ids": [d["id"] for d in affected if d["concrete_volume"] == 0],
        "volume_errors_for_affected_count": sum(any("体積" in e for e in d["calculation_errors"]) for d in affected),
        "returned_total_concrete_volume": result["total_concrete_volume"],
        "completion": result["completion"],
    }
    return summary, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--private-output", type=Path)
    args = parser.parse_args()
    requirements, constants, rounding = pure_dependencies()
    output = {"rounding_reproduction": rounding_repro(rounding)}
    assert output["rounding_reproduction"]["reproduced"]
    if args.snapshot:
        assert not args.snapshot.resolve().is_relative_to(ROOT)
        snapshot = json.loads(args.snapshot.read_text())
        summary, detailed = missing_volume_repro(snapshot, requirements, constants, rounding)
        output["missing_volume_reproduction"] = summary
        if args.private_output:
            assert not args.private_output.resolve().is_relative_to(ROOT)
            args.private_output.write_text(json.dumps(detailed, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(output, ensure_ascii=False, indent=2))
