"""Bounded value-level observations, not an automatic adoption decision."""
from copy import deepcopy
import math
from typing import Any

FIELD_UNITS = {**{key: "m" for key in ("width", "depth", "height", "length_m", "pos_z", "relative_x", "relative_y")},
               **{f"properties.{key}": "mm" for key in ("riser", "tread", "pitch_mm")},
               "properties.count": "count", "properties.step_count": "count", "properties.on_ground": "boolean"}
AXES = ("X", "Y", "Z", "local_width", "local_depth", "local_length", "unknown")
MAX_FIELD_READINGS = 128


def field_readings_schema() -> dict:
    number = {"type": "NUMBER", "nullable": True}
    string = {"type": "STRING", "nullable": True}
    return {"type": "ARRAY", "nullable": True, "items": {
        "type": "OBJECT", "properties": {
            "field": {"type": "STRING", "enum": list(FIELD_UNITS)},
            "numeric_value": number, "boolean_value": {"type": "BOOLEAN", "nullable": True},
            "unit": {"type": "STRING", "enum": ["m", "mm", "count", "boolean", "unknown"]},
            "axis": {"type": "STRING", "enum": list(AXES)},
            "basis": {"type": "STRING", "enum": ["design", "shop", "unknown"]},
            "source_text": string,
            "bbox_2d": {"type": "ARRAY", "items": {"type": "NUMBER"}, "nullable": True},
            "source_scope": {"type": "STRING", "enum": ["current_view", "referenced_view", "unknown"]},
            "reference_text": string,
        }, "required": ["field", "unit", "source_scope"]}}


def _number(value: Any) -> float | int | None:
    if type(value) not in (int, float):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def _label(value: Any, limit: int = 1024) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


def _bbox(value: Any) -> list | None:
    if not isinstance(value, list) or len(value) != 4:
        return None
    if any(_number(x) is None or not 0 <= x <= 1 for x in value):
        return None
    if value[0] >= value[2] or value[1] >= value[3]:
        return None
    return list(value)


def normalize_field_readings(raw: Any) -> tuple[list[dict], list[str]]:
    if raw is None:
        return [], []  # Legacy evidence is not silently upgraded to v2.
    if not isinstance(raw, list):
        return [], ["field_readings.malformed"]
    issues = ["field_readings.truncated"] if len(raw) > MAX_FIELD_READINGS else []
    readings = []
    for item in raw[:MAX_FIELD_READINGS]:
        if not isinstance(item, dict) or not isinstance(item.get("field"), str) or item["field"] not in FIELD_UNITS:
            issues.append("field_readings.malformed")
            continue
        field = item["field"]
        unit = item.get("unit")
        expected = FIELD_UNITS[field]
        number, boolean = _number(item.get("numeric_value")), item.get("boolean_value")
        canonical = None
        errors = []
        if expected == "boolean":
            if unit == "boolean" and (boolean is None or type(boolean) is bool) and item.get("numeric_value") is None:
                canonical = boolean
            else:
                errors.append("value_or_unit")
        elif item.get("boolean_value") is not None:
            errors.append("value_or_unit")
        elif number is not None and unit in ("m", "mm") and expected in ("m", "mm"):
            canonical = number * (0.001 if unit == "mm" and expected == "m" else 1000 if unit == "m" and expected == "mm" else 1)
        elif number is not None and unit == expected == "count" and number >= 0 and float(number).is_integer():
            canonical = number
        elif item.get("numeric_value") is not None or unit != expected:
            errors.append("value_or_unit")
        if canonical is not None and expected != "boolean" and _number(canonical) is None:
            canonical = None
            errors.append("value_or_unit")
        if expected not in ("boolean",) and field not in ("pos_z", "relative_x", "relative_y") and canonical is not None and canonical < 0:
            canonical = None
            errors.append("value_or_unit")
        axis = item.get("axis") if item.get("axis") in AXES else "unknown"
        scope = item.get("source_scope") if item.get("source_scope") in ("current_view", "referenced_view", "unknown") else "unknown"
        text = _label(item.get("source_text"))
        box = _bbox(item.get("bbox_2d"))
        if item.get("bbox_coordinate_space") in ("invalid_tile", "unknown", "unresolved_reference"):
            box = None
        if item.get("bbox_2d") is not None and box is None:
            errors.append("bbox")
        if scope != "current_view":
            errors.append("source_reference")
            box = None  # Cannot locate another drawing in the current image.
        if not text:
            errors.append("source_text")
        if box is None:
            errors.append("bbox")
        if axis == "unknown" and expected == "m":
            errors.append("axis")
        if canonical is None:
            errors.append("value")
        if any(isinstance(item.get(key), str) and len(item[key].strip()) > 1024 for key in ("source_text", "reference_text")):
            errors.append("truncated")
        basis = item.get("basis") if item.get("basis") in ("design", "shop", "unknown") else "unknown"
        reading = {"field": field, "numeric_value": number, "boolean_value": boolean if type(boolean) is bool else None,
                   "unit": unit if unit in ("m", "mm", "count", "boolean", "unknown") else "unknown",
                   "canonical_value": canonical, "canonical_unit": expected, "axis": axis, "basis": basis,
                   "source_text": text, "bbox_2d": box, "source_scope": scope,
                   "reference_text": _label(item.get("reference_text")), "issues": sorted(set(errors))}
        # Internal tile provenance is written by the deterministic merger.
        for key in ("tile_id", "item_index"):
            if type(item.get(key)) is int and item[key] >= 0:
                reading[key] = item[key]
        if item.get("bbox_coordinate_space") in ("page", "invalid_tile", "unknown", "unresolved_reference"):
            reading["bbox_coordinate_space"] = item["bbox_coordinate_space"]
        if isinstance(item.get("tile_sources"), list):
            reading["tile_sources"] = [{
                "tile_id": source["tile_id"], "item_index": source["item_index"],
                "field_reading_index": source["field_reading_index"],
                "local_bbox_2d": _bbox(source.get("local_bbox_2d")),
            } for source in item["tile_sources"][:128]
                if isinstance(source, dict) and all(type(source.get(key)) is int and source[key] >= 0
                    for key in ("tile_id", "item_index", "field_reading_index"))]
        readings.append(reading)
        issues.extend(f"field_readings.{field}.{error}" for error in errors)
    for field in FIELD_UNITS:
        group = [r for r in readings if r["field"] == field and r["canonical_value"] is not None]
        by_basis = {}
        for r in group:
            by_basis.setdefault(r["basis"], set()).add((r["canonical_value"], r["axis"]))
        if any(len(values) > 1 for values in by_basis.values()):
            issues.append(f"field_readings.{field}.conflict")
    return readings, list(dict.fromkeys(issues))


def bind_field_sources(readings: list[dict], source: dict) -> list[dict]:
    """Only the supplied current-view identity is trustworthy; references stay unresolved."""
    result = deepcopy(readings)
    for item in result:
        known = item["source_scope"] == "current_view"
        item["source"] = {key: source.get(key) if known else None for key in ("drawing_id", "page", "content_sha256")}
        item["source"]["bbox_2d"] = deepcopy(item["bbox_2d"])
        item["source"]["bbox_space"] = "page_normalized"
        item["source"]["reference_text"] = item["reference_text"]
        item["source"]["reference_status"] = "current_view" if known else "unresolved"
    return result


def member_field_readings(member: dict) -> tuple[list[dict], list[str]]:
    evidence = member.get("input_evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    readings, issues = normalize_field_readings(evidence.get("field_readings"))
    for field in FIELD_UNITS:
        group = [r for r in readings if r["field"] == field and r["canonical_value"] is not None]
        if not group:
            continue
        values = {r["canonical_value"] for r in group}
        if len(values) > 1:
            issues.append(f"field_readings.{field}.ambiguous")
        props = member.get("properties")
        declared = props.get(field.split(".", 1)[1]) if field.startswith("properties.") and isinstance(props, dict) else member.get(field)
        if declared is None:
            continue  # A candidate is not automatically adopted into the missing value.
        if FIELD_UNITS[field] == "boolean":
            matches = type(declared) is bool and any(type(v) is bool and v is declared for v in values)
        else:
            number = _number(declared)
            matches = number is not None and any(math.isclose(number, v, rel_tol=0, abs_tol=1e-9) for v in values)
        if not matches:
            issues.append(f"field_readings.{field}.declared_value_mismatch")
    return readings, list(dict.fromkeys(issues))
