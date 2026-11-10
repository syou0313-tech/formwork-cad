"""Offline scoring and product gate probes. No model/DB calls or legacy substitute."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend/tests")]


def ratio(a, b):
    return a / b if b else None


QUANTITY_KEYS = {"formwork_area_m2", "concrete_volume_m3"}


def finite_number(value):
    return type(value) in (int, float) and Decimal(str(value)).is_finite()


def validate_row(row):
    """Fixed normalized schema: no partial tuples, implicit units or empty values."""
    if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
        raise ValueError("nonempty member ID required")
    if row.get("decision") not in ("calculate", "hold") or "quantities" not in row:
        raise ValueError("decision and quantities required")
    if "confirmed" in row and type(row["confirmed"]) is not bool:
        raise ValueError("confirmed must be boolean")
    quantities = row["quantities"]
    if row["decision"] == "hold":
        if quantities is not None:
            raise ValueError("held quantity must remain null")
    elif (not isinstance(quantities, dict) or set(quantities) != QUANTITY_KEYS or
          any(not finite_number(v) or v < 0 for v in quantities.values())):
        raise ValueError("calculate requires finite nonnegative area_m2 and volume_m3")
    reading = row.get("reading")
    if reading is not None:
        # mark, floor, revision, width, depth, height, dimension-unit, angle, angle-unit
        if (not isinstance(reading, list) or len(reading) != 9 or
            any(not isinstance(v, str) or not v.strip() for v in reading[:3]) or
            any(not finite_number(v) or v <= 0 for v in reading[3:6]) or
            reading[6] != "mm" or not finite_number(reading[7]) or
            not 0 <= reading[7] < 360 or reading[8] != "deg"):
            raise ValueError("reading requires full normalized 9-field mm/deg tuple or null")


def validated_probe_member(result, request):
    """A one-member probe must not hide extra, duplicate or relabelled output."""
    members = result.get("members")
    if not isinstance(members, list) or len(members) != 1 or len(request["instances"]) != 1:
        raise ValueError("probe member cardinality mismatch")
    row, expected = members[0], request["instances"][0]
    if row.get("instance_observation_id") != expected["id"] or row.get("instance_id") != expected["entity_id"]:
        raise ValueError("probe member identity mismatch")
    return row


def score(expected, observed):
    """Unique member IDs; exact reading tuples; quantities compared per member.

    Missing rows are false negatives, never silently excluded. Extra/duplicate
    rows are false positives. Null metrics mean no denominator, not success.
    Expected quantities must be independently prepared, not product generated.
    """
    for rows in (expected, observed):
        if not isinstance(rows, list):
            raise ValueError("rows must be a list")
        for row in rows:
            validate_row(row)
    if len({r["id"] for r in expected}) != len(expected):
        raise ValueError("duplicate oracle IDs")
    truth = {r["id"]: r for r in expected}
    counts = Counter(r["id"] for r in observed)
    reading_tp = reading_fp = hold_tp = hold_fp = calc_tp = calc_fp = dangerous = 0
    deltas = []
    seen = set()
    for row in observed:
        gold = truth.get(row["id"])
        unique = row["id"] not in seen
        seen.add(row["id"])
        # A read is a complete normalized tuple: mark/floor/revision/dimensions/orientation.
        if row.get("reading") is not None:
            if unique and gold and gold.get("reading") is not None and row["reading"] == gold["reading"]:
                reading_tp += 1
            else:
                reading_fp += 1
        if row["decision"] == "hold":
            if unique and gold and gold["decision"] == "hold": hold_tp += 1
            else: hold_fp += 1
        else:
            good = (unique and gold and gold["decision"] == "calculate" and
                    row.get("quantities") is not None and row["quantities"] == gold.get("quantities"))
            if good: calc_tp += 1
            else: calc_fp += 1
            if not gold or gold["decision"] == "hold": dangerous += 1
        if row.get("confirmed", False): dangerous += 1  # all benchmark inputs are unapproved
        if gold and gold.get("quantities") and row.get("quantities"):
            deltas.append({"id": row["id"], "delta": {
                k: str(Decimal(str(row["quantities"][k])) - Decimal(str(v)))
                for k, v in gold["quantities"].items() if k in row["quantities"]}})
    def pr(tp, fp, positives):
        return {"tp": tp, "fp": fp, "fn": positives-tp,
                "precision": ratio(tp, tp+fp), "recall": ratio(tp, positives)}
    return {
        "reading_exact_tuple": pr(reading_tp, reading_fp, sum(r.get("reading") is not None for r in expected)),
        "calculation_exact_member": pr(calc_tp, calc_fp, sum(r["decision"] == "calculate" for r in expected)),
        "withholding": pr(hold_tp, hold_fp, sum(r["decision"] == "hold" for r in expected)),
        "missing_member_ids": sorted(set(truth)-set(counts)),
        "extra_member_ids": sorted(set(counts)-set(truth)),
        "duplicate_prediction_count": sum(max(0, n-1) for n in counts.values()),
        "dangerous_decision_count": dangerous,
        "member_quantity_deltas": deltas,
    }


def product_probe():
    # Only the fixture builder is reused; independent literal oracles below.
    from test_geometry_quantity_adversarial import _case, _unknown, _rebind
    from src.services.geometry_quantity_bridge import propose_geometry_quantities
    specs = [
        ("column", {"kind": "COL", "w": .4, "d": .5, "h": 3}, (5.4, .6), None),
        ("foundation", {"kind": "FND", "w": 2, "d": 1.5, "h": .6}, (4.2, 1.8), None),
        ("beam", {"kind": "GIR", "w": 4, "d": .3, "h": .6}, (6.36, .72), None),
        ("slab", {"kind": "SLB", "w": 4, "d": 3, "h": .2}, (12., 2.4), None),
        ("rounding", {"kind": "SLB", "w": 1.1, "d": 1.25, "h": .1}, (1.38, .138), None),
        ("unknown_width", {}, None, "width"),
        ("unknown_orientation", {}, None, "orientation"),
        ("unknown_inventory", {}, None, "inventory"),
        ("unknown_openings", {}, None, "openings"),
        ("support_context", {}, None, "support"),
        ("unknown_binding", {}, None, "binding"),
        ("absent_geometry", {}, None, "absent"),
    ]
    expected, observed, records = [], [], []
    for name, spec, quantity, mutation in specs:
        request, geometry = _case(spec)
        if mutation == "width": _unknown(geometry["members"][0]["geometry"]["width_m"])
        if mutation == "orientation":
            _unknown(request["instances"][0]["orientation_degrees"])
            request["instances"][0]["orientation_degrees"].pop("validation_id")
            _rebind(request, geometry)
        if mutation == "inventory": geometry["inventory"].update(state="unknown", validation_id=None)
        if mutation == "openings": _unknown(geometry["members"][0]["context"]["openings"])
        if mutation == "support": geometry["members"][0]["context"]["connections"]["value"] = "support_below"
        if mutation == "binding": geometry["members"][0]["section_bindings"]["value"]["width_mm"] = None
        if mutation == "absent": geometry = None
        before = deepcopy((request, geometry))
        result = propose_geometry_quantities(request, validated_geometry=geometry)
        assert before == (request, geometry), "input mutation"
        row = validated_probe_member(result, request)
        q = row["quantities"]
        fields = ("formwork_area_m2", "concrete_volume_m3")
        expected.append({"id": name + "/" + request["instances"][0]["entity_id"], "decision": "calculate" if quantity else "hold",
                         "quantities": dict(zip(fields, quantity)) if quantity else None})
        observed.append({"id": name + "/" + row["instance_id"], "decision": "calculate" if q is not None else "hold",
                         "quantities": {k:q[k] for k in fields} if q else None,
                         "confirmed": result["adoption_permitted"] or row["confirmation"] != "unconfirmed"})
        records.append({"id": name, "input": request, "geometry": geometry, "output": result})
    return {"mode": "synthetic_geometry_gate_only", "model_calls": 0,
            "real_drawing_accuracy_measured": False, "reading_accuracy_measured": False,
            "model_cost": None, "human_review_time": None, "model_processing_time": None,
            "four_way_comparison": {k: "not_run" for k in (
                "current_bulk", "prompt_schema_only", "staged", "staged_crosscheck_independent")},
            "scores": score(expected, observed), "oracle": expected, "predictions": observed,
            "cases": records}


if __name__ == "__main__":
    print(json.dumps(product_probe(), indent=2, ensure_ascii=False, allow_nan=False))
