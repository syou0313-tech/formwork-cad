"""Versioned AI reading evidence, before schedule adoption or geometry derivation.

This is an observation, never a human approval or a quantity input. Runtime
source context is supplied by the caller, not accepted from model output.
"""
from copy import deepcopy
import math
from typing import Any, Literal, TypedDict
from src.services.field_reading_evidence import member_field_readings, bind_field_sources

READING_CONTRACT_VERSION = 2
READING_SCHEMA_VERSION = "member-reading-v2"
METRE_FIELDS = ("width", "depth", "height", "length_m", "pos_z", "relative_x", "relative_y")
PROPERTY_UNITS = {"step_count": "count", "riser": "mm", "tread": "mm",
                  "pitch_mm": "mm", "count": "count", "on_ground": "boolean"}

class ReadingField(TypedDict):
    value: Any
    unit: str
    status: Literal["unknown", "candidate", "unresolved", "ambiguous", "conflicting"]
    origin: Literal["ai", "derived"]
    axis: str | None
    candidates: list[dict]


def member_reading_schema(evidence_schema: dict, *, tile: bool = False) -> dict:
    """Fresh common provider schema for single-image and tile observations."""
    number = {"type": "NUMBER", "nullable": True}
    string = {"type": "STRING", "nullable": True}
    props = {
        "type": {"type": "STRING"}, "name": {"type": "STRING"},
        **{key: deepcopy(number) for key in METRE_FIELDS},
        "is_anchor": {"type": "BOOLEAN", "nullable": True},
        "pickup_order": {"type": "INTEGER", "nullable": True},
        "confidence": deepcopy(number),
        **{key: deepcopy(string) for key in ("grid_x", "grid_y", "grid_location", "from_grid", "to_grid", "direction")},
        "input_evidence": deepcopy(evidence_schema),
        "bbox_2d": {"type": "ARRAY", "items": {"type": "NUMBER"}, "nullable": not tile},
        "properties": {"type": "OBJECT", "nullable": True, "properties": {
            **{key: deepcopy(number) for key in ("step_count", "riser", "tread", "pitch_mm")},
            "count": {"type": "INTEGER", "nullable": True},
            "on_ground": {"type": "BOOLEAN", "nullable": True},
        }},
    }
    return {"type": "OBJECT", "properties": props, "required": ["type", "name", "bbox_2d"]}


def _safe_number(value: Any) -> float | int | None:
    if type(value) not in (int, float):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def reading_observation(member: dict, *, drawing_id: str | None,
                        page: int, content_sha256: str, source_format: str,
                        extraction_mode: str) -> dict:
    """Keep raw alternatives and units without choosing a dimension or axis.

    Missing evidence is explicit. A direction such as X is a member direction,
    not proof that width is the world X dimension (notably rotated F2 types).
    The complete source and original evidence remain separate from derived data.
    """
    evidence = member.get("input_evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    unresolved = evidence.get("unresolved_fields")
    unresolved = unresolved if isinstance(unresolved, list) else []
    conflicts = member.get("_reading_conflict_fields") or []
    value_readings, value_issues = member_field_readings(member)
    bound_readings = bind_field_sources(value_readings, {
        "drawing_id": drawing_id, "page": page, "content_sha256": content_sha256})
    fields: dict[str, ReadingField] = {}
    properties = member.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    for key, unit in {**{key: "m" for key in METRE_FIELDS},
                      **{f"properties.{key}": unit for key, unit in PROPERTY_UNITS.items()}}.items():
        raw = properties.get(key.split(".", 1)[1]) if key.startswith("properties.") else member.get(key)
        value = raw if unit == "boolean" and type(raw) is bool else (
            None if unit == "boolean" else _safe_number(raw))
        status = "unknown" if value is None else "candidate"
        if key in unresolved:
            status = "unresolved"
        if key in conflicts:
            status = "conflicting"
        candidates = [item for item in bound_readings if item["field"] == key]
        axes = {item["axis"] for item in candidates}
        values = {item["canonical_value"] for item in candidates if item["canonical_value"] is not None}
        if any(issue.startswith(f"field_readings.{key}.") for issue in value_issues):
            status = "unresolved"
        # Conflict > multiple alternatives > missing evidence. All reasons remain
        # in field_evidence_issues; no status means human-confirmed input.
        if len(values) > 1:
            status = "ambiguous"
        if f"field_readings.{key}.conflict" in value_issues or key in conflicts:
            status = "conflicting"
        fields[key] = {"value": value, "unit": unit, "status": status,
                       # 分割読取と、符号の一覧を使う読取（label）は、位置を通り芯から計算している
                       "origin": ("derived" if extraction_mode in ("tiled", "label")
                                  and key in ("relative_x", "relative_y") else "ai"),
                       "axis": next(iter(axes)) if len(axes) == 1 and "unknown" not in axes else None,
                       "candidates": candidates}
    keys = ("type", "name", "direction", "grid_x", "grid_y", "from_grid", "to_grid", "grid_location",
            "bbox_2d", "input_evidence", "_input_evidence_alternatives", "_reading_conflicts")
    return {
        "version": READING_CONTRACT_VERSION, "schema_version": READING_SCHEMA_VERSION,
        "origin": "ai", "confirmation": "unconfirmed",
        "source": {"drawing_id": drawing_id, "page": page, "content_sha256": content_sha256,
                   "format": source_format, "mode": extraction_mode,
                   "bbox_2d": deepcopy(member.get("bbox_2d")), "bbox_space": "page_normalized",
                   "bbox_origin": "tile_union" if extraction_mode == "tiled" else "ai",
                   "coordinate_derivation": {"tiled": "canonical_grid_and_anchor_rebase",
                                             "label": "grid_dimension_text_and_ai_endpoints"}.get(extraction_mode)},
        "member": {"name": member.get("name"), "type": member.get("type")},
        "fields": fields,
        "field_evidence_issues": value_issues,
        "evidence": {key: deepcopy(member.get(key)) for key in keys},
    }
