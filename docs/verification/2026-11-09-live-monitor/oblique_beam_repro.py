"""Offline reproduction of an unresolved beam span; no service imports or DB access."""
import ast
import copy
import hashlib
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[3]
    source = root / "backend/src/services/import_pipeline_service.py"
    contents = source.read_bytes()
    tree = ast.parse(contents)
    service = next(node for node in tree.body
                   if isinstance(node, ast.ClassDef) and node.name == "ImportPipelineService")
    method = copy.deepcopy(next(node for node in service.body
                                if isinstance(node, ast.FunctionDef)
                                and node.name == "_resolve_beam_geometry"))
    method.decorator_list = []
    namespace = {}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                 str(source), "exec"), namespace)
    # Synthetic unresolved direction. No real project data or guessed span is supplied.
    candidate = {
        "type": "FGB", "from_grid": "Y1", "to_grid": "Y2", "direction": None,
        "width": 0.4, "depth": 0.6, "height": 0.6,
    }
    result = namespace["_resolve_beam_geometry"](candidate, [0.0, 8.5], [0.0, 6.0])
    dimensions = [result[key] for key in ("width", "depth", "height")]
    reproduced = all(value > 0 for value in dimensions) and result.get("direction") is None
    print(json.dumps({
        "kind": "exact_current_function_offline_reproduction", "database_access": False,
        "source_sha256": hashlib.sha256(contents).hexdigest(),
        "source": "backend/src/services/import_pipeline_service.py:592",
        "from_to_present": True, "unsupported_direction": None,
        "output_dimensions_m": dimensions, "all_dimensions_positive": all(v > 0 for v in dimensions),
        "span_marked_unknown": result.get("depth") == 0,
        "reproduced": reproduced,
        "cause": "from_grid/to_grid present chooses resolver; unknown direction returns original cross-section values without unresolved-span fallback",
    }, indent=2))
    if not reproduced:
        raise SystemExit("Behavior changed: reassess the unresolved-span finding.")


if __name__ == "__main__":
    main()
