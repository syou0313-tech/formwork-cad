"""Lossless, bounded assessment of legacy readings for correspondence.

This module has no IO, model, database, adoption or approval path. A mapping is
independent caller input, never a legacy/model-supplied trusted catalog. It binds
one exact original occurrence to one separately established correspondence
observation. Hashes detect changed content; they do not authenticate a caller.

The bridge does not reconstruct observations already lost by legacy tile
merging. Such records remain unresolved, even with a supplied entity identity.
There is no geometric deduplication or automatic conversion of direction into
an angle, height into section thickness, or a sheet label into revision scope.
"""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
from typing import Any

from src.services.drawing_correspondence import resolve_drawing_correspondence
from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_digest, canonical_json,
    validate_sha256, validate_unit_id,
)

BRIDGE_VERSION = "correspondence-observation-bridge-v1"
_MAPPING_KEYS = {"input_index", "input_digest", "role", "observation"}
_ROLES = ("member_types", "instances")
# Exact legacy vocabulary only. Extended kinds are not silently mapped to other.
_LEGACY_KINDS = {
    "COL": "column", "GIR": "beam", "BEM": "beam", "WAL": "wall",
    "SLB": "slab", "FND": "foundation",
    "column": "column", "beam": "beam", "wall": "wall",
    "slab": "slab", "foundation": "foundation",
}
_LIMITATIONS = [
    "caller_mapping_and_evidence_are_not_authenticated",
    "source_bytes_authorization_and_freshness_not_checked",
    "legacy_discarded_observations_cannot_be_reconstructed",
    "no_floor_range_expansion_or_geometry",
    "not_approved_for_adoption",
]


def _fail(code: str, path: str = "$") -> None:
    raise HarnessContractError(code, path)


def legacy_observation_digest(observation: Any, *, limits: Limits = Limits()) -> str:
    """Digest exact JSON without accepting or upgrading its meaning."""
    return canonical_digest(observation, limits)


def _source(raw: Any) -> tuple[dict | None, list[str]]:
    if type(raw) is not dict:
        return None, ["legacy_observation_not_object"]
    source = raw.get("source")
    if type(source) is not dict:
        return None, ["legacy_source_missing"]
    reasons = []
    document, sha, page = (
        source.get("drawing_id"), source.get("content_sha256"), source.get("page"),
    )
    try:
        if type(document) is not str:
            raise HarnessContractError("invalid_unit_id")
        validate_unit_id(document)
    except HarnessContractError:
        reasons.append("legacy_document_identity_missing_or_invalid")
    try:
        if type(sha) is not str or validate_sha256(sha) != sha:
            raise HarnessContractError("invalid_sha256")
    except HarnessContractError:
        reasons.append("legacy_source_fingerprint_missing_or_invalid")
    if type(page) is not int or not 1 <= page <= 100000:
        reasons.append("legacy_page_missing_or_invalid")
    return (
        None if reasons else {"document_id": document, "source_sha256": sha, "page": page},
        reasons,
    )


def _lineage(raw: Any) -> list[dict]:
    """Index provenance paths without normalizing or dropping any raw content."""
    result = []

    def visit(value: Any, path: list) -> None:
        if type(value) is dict:
            if "tile_id" in value or "tile_sources" in value:
                result.append({"path": list(path)})
            for key in sorted(value):
                visit(value[key], [*path, key])
        elif type(value) is list:
            for index, item in enumerate(value):
                visit(item, [*path, index])
    visit(raw, [])
    return result


def _box(raw: Any) -> list | None:
    if type(raw) is not dict or type(raw.get("source")) is not dict:
        return None
    source = raw["source"]
    if source.get("bbox_space") != "page_normalized":
        return None
    box = source.get("bbox_2d")
    if (type(box) is not list or len(box) != 4
            or any(type(x) not in (int, float) or not 0 <= x <= 1 for x in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        return None
    return box


def _legacy_reasons(raw: Any, lineage: list) -> list[str]:
    if type(raw) is not dict:
        return []
    reasons = []
    if raw.get("version") != 2 or type(raw.get("version")) is not int or raw.get("schema_version") != "member-reading-v2":
        reasons.append("legacy_schema_unrecognized")
    if raw.get("origin") != "ai" or raw.get("confirmation") != "unconfirmed":
        reasons.append("legacy_authority_unrecognized")
    source = raw.get("source")
    if type(source) is dict:
        if source.get("mode") == "tiled" or source.get("bbox_origin") == "tile_union":
            reasons.append("legacy_tile_merge_inventory_unverified")
    if lineage and _box(raw) is None:
        reasons.append("tile_overlap_location_unknown")
    fields = raw.get("fields")
    if type(fields) is not dict:
        reasons.append("legacy_fields_missing_or_invalid")
    else:
        for key, field in sorted(fields.items()):
            if type(field) is not dict:
                reasons.append("legacy_field_malformed:" + key)
            elif field.get("status") not in ("candidate", "unknown"):
                reasons.append("legacy_field_unresolved:" + key)
    issues = raw.get("field_evidence_issues")
    if type(issues) is not list or issues:
        reasons.append("legacy_field_evidence_unresolved")
    evidence = raw.get("evidence")
    if type(evidence) is dict:
        if evidence.get("_reading_conflicts"):
            reasons.append("legacy_reading_conflicts")
        if evidence.get("_input_evidence_alternatives"):
            reasons.append("legacy_evidence_alternatives_unresolved")
        original = evidence.get("input_evidence")
        if type(original) is dict and original.get("unresolved_fields"):
            reasons.append("legacy_input_evidence_unresolved")
    return reasons


def _numeric_matches(field: Any, fact: dict, *, unit: str, factor: int) -> bool:
    if type(field) is not dict or field.get("status") != "candidate":
        return False
    if field.get("origin") != "ai" or field.get("unit") != unit:
        return False
    value = field.get("value")
    if type(value) not in (int, float):
        return False
    candidates = field.get("candidates")
    if type(candidates) is not list or not candidates:
        return False
    for candidate in candidates:
        if (type(candidate) is not dict or candidate.get("issues") != []
                or candidate.get("source_scope") != "current_view"
                or candidate.get("canonical_unit") != unit
                or type(candidate.get("canonical_value")) not in (int, float)
                or Fraction(str(candidate["canonical_value"])) != Fraction(str(value))):
            return False
        reported = candidate.get("numeric_value")
        reported_unit = candidate.get("unit")
        if type(reported) not in (int, float) or reported_unit not in ((unit, "mm") if unit == "m" else (unit,)):
            return False
        conversion = Fraction(1, 1000) if unit == "m" and reported_unit == "mm" else 1
        if Fraction(str(reported)) * conversion != Fraction(str(candidate["canonical_value"])):
            return False
    return Fraction(str(value)) * factor == Fraction(str(fact["value"]))


def _projection_reasons(raw: dict, target: dict, role: str) -> list[str]:
    """Do not let a trusted context mapping silently correct legacy values."""
    reasons = []
    member, fields, evidence = raw.get("member"), raw.get("fields"), raw.get("evidence")
    member = member if type(member) is dict else {}
    fields = fields if type(fields) is dict else {}
    evidence = evidence if type(evidence) is dict else {}
    raw_source = raw.get("source") if type(raw.get("source")) is dict else {}
    for name, field in fields.items():
        if type(field) is not dict:
            continue
        candidates = field.get("candidates")
        if type(candidates) is not list:
            reasons.append("legacy_field_candidates_malformed:" + name)
            continue
        for candidate in candidates:
            if type(candidate) is not dict:
                reasons.append("legacy_field_candidate_malformed:" + name)
                continue
            candidate_source = candidate.get("source")
            if (candidate.get("source_scope") != "current_view"
                    or type(candidate_source) is not dict
                    or candidate_source.get("reference_status") != "current_view"
                    or any(candidate_source.get(key) != raw_source.get(key)
                           for key in ("drawing_id", "content_sha256", "page"))):
                reasons.append("legacy_field_source_unresolved:" + name)
            if candidate.get("issues") != []:
                reasons.append("legacy_field_candidate_unresolved:" + name)
            if candidate.get("field") != name:
                reasons.append("legacy_candidate_field_mismatch:" + name)
            if field.get("axis") is not None and candidate.get("axis") != field["axis"]:
                reasons.append("legacy_candidate_axis_mismatch:" + name)
    mark = target["mark"]
    if mark["state"] == "observed" and member.get("name") != mark["value"]:
        reasons.append("legacy_mark_projection_mismatch")
    raw_kind = member.get("type")
    expected_kind = _LEGACY_KINDS.get(raw_kind) if type(raw_kind) is str else None
    if expected_kind is None:
        reasons.append("legacy_member_kind_unknown")
    if role == "member_types":
        if expected_kind is not None and expected_kind != target["member_kind"]:
            reasons.append("legacy_member_kind_projection_mismatch")
        # Width and depth have an explicit same-axis metre -> millimetre
        # conversion. Height/thickness/diameter semantic inference is forbidden.
        bindings = {"width_mm": ("width", "m", 1000), "depth_mm": ("depth", "m", 1000)}
        for key, fact in target["cross_section"].items():
            if fact["state"] == "unknown":
                continue
            if fact["state"] != "observed":
                reasons.append("legacy_dimension_state_projection_mismatch:" + key)
                continue
            binding = bindings.get(key)
            if binding is None:
                reasons.append("legacy_section_semantics_unavailable:" + key)
            elif not _numeric_matches(fields.get(binding[0]), fact, unit=binding[1], factor=binding[2]):
                reasons.append("legacy_dimension_projection_mismatch:" + key)
        for target_key, raw_key in (("width_axis", "width"), ("depth_axis", "depth")):
            fact = target["section_axes"][target_key]
            field = fields.get(raw_key)
            if fact["state"] not in ("unknown", "observed"):
                reasons.append("legacy_axis_state_projection_mismatch:" + target_key)
            if fact["state"] == "observed" and (
                    type(field) is not dict or field.get("status") != "candidate"
                    or field.get("axis") != fact["value"]
                    or type(field.get("candidates")) is not list or not field["candidates"]
                    or any(type(candidate) is not dict or candidate.get("axis") != fact["value"]
                           for candidate in field["candidates"])):
                reasons.append("legacy_axis_projection_mismatch:" + target_key)
    else:
        angle = target["orientation_degrees"]
        if angle["state"] not in ("unknown", "observed"):
            reasons.append("legacy_orientation_state_projection_mismatch")
        if angle["state"] == "observed" and not _numeric_matches(
                fields.get("orientation_degrees"), angle, unit="degree", factor=1):
            reasons.append("legacy_orientation_unavailable")
        grid = target["grid_reference"]
        if grid["state"] not in ("unknown", "observed"):
            reasons.append("legacy_grid_state_projection_mismatch")
        if grid["state"] == "observed" and evidence.get("grid_location") != grid["value"]:
            reasons.append("legacy_grid_projection_mismatch")
    return reasons


def assess_legacy_observations(
    observations: list, *, mappings: list | None = None,
    source_manifest: list | None = None, trusted_evidence: list | None = None,
    limits: Limits = Limits(),
) -> dict:
    """Return an all-or-nothing request plus a lossless assessment.

    Each explicit mapping has input_index, input_digest, role (member_types or
    instances), and a complete independently established resolver observation.
    Context may be supplied by that mapping; existing unknown/conflicting
    dimensions cannot be replaced by it. Unrepresentable original readings
    remain present and block the complete correspondence_request.

    Every original occurrence is retained, including exact retries. Only an
    identical original AND identical mapped observation with the same explicit
    observation ID may share a request entry. Equal content without that
    identity is not deduplicated. A valid request remains proposal-only.
    """
    mappings = [] if mappings is None else mappings
    source_manifest = [] if source_manifest is None else source_manifest
    trusted_evidence = [] if trusted_evidence is None else trusted_evidence
    inputs = {"observations": observations, "mappings": mappings,
              "source_manifest": source_manifest, "trusted_evidence": trusted_evidence}
    canonical_json(inputs, limits)
    if any(type(value) is not list for value in inputs.values()):
        _fail("invalid_legacy_bridge_inputs")
    original = deepcopy(inputs)
    # Validate independent registries even when no reading can be transformed.
    base = {"member_types": [], "instances": [],
            "source_manifest": original["source_manifest"],
            "trusted_evidence": original["trusted_evidence"]}
    resolve_drawing_correspondence(**base, limits=limits)
    by_index = {}
    for position, mapping in enumerate(original["mappings"]):
        path = f"$.mappings[{position}]"
        if type(mapping) is not dict or set(mapping) != _MAPPING_KEYS:
            _fail("invalid_legacy_mapping", path)
        index = mapping["input_index"]
        if type(index) is not int or not 0 <= index < len(observations):
            _fail("invalid_legacy_mapping_index", path)
        if index in by_index:
            _fail("duplicate_legacy_mapping_index", path)
        if type(mapping["role"]) is not str or mapping["role"] not in _ROLES:
            _fail("invalid_legacy_mapping_role", path)
        digest = mapping["input_digest"]
        if type(digest) is not str or validate_sha256(digest) != digest:
            _fail("invalid_legacy_mapping_digest", path)
        # Invalid target schema or evidence references are rejected, not repaired.
        trial = deepcopy(base)
        trial[mapping["role"]] = [mapping["observation"]]
        resolve_drawing_correspondence(**trial, limits=limits)
        by_index[index] = mapping

    rows, sources, boxes, identity_groups = [], [], [], {}
    manifest = {(x["document_id"], validate_sha256(x["source_sha256"])): x for x in source_manifest}
    for index, raw in enumerate(original["observations"]):
        digest = legacy_observation_digest(raw, limits=limits)
        source, reasons = _source(raw)
        lineage = _lineage(raw)
        reasons.extend(_legacy_reasons(raw, lineage))
        mapping = by_index.get(index)
        row = {"input_index": index, "input_digest": digest,
               "mapped_observation_id": None, "role": None,
               "idempotent_of_input_index": None, "tile_provenance_paths": lineage,
               "transform_ready": False, "unresolved_reasons": reasons}
        rows.append(row)
        sources.append(source)
        boxes.append(_box(raw))
        if source is not None:
            declared = manifest.get((source["document_id"], source["source_sha256"]))
            if declared is None:
                reasons.append("legacy_source_not_in_manifest")
            elif source["page"] > declared["page_count"]:
                reasons.append("legacy_source_page_out_of_range")
        if mapping is None:
            reasons.extend(["trusted_mapping_missing", "observation_identity_unknown",
                            "entity_identity_unknown", "floor_unknown",
                            "revision_unknown", "scope_unknown"])
            continue
        target = mapping["observation"]
        row.update(mapped_observation_id=target["id"], role=mapping["role"])
        identity_groups.setdefault(target["id"], []).append(index)
        if mapping["input_digest"] != digest:
            reasons.append("legacy_mapping_digest_mismatch")
        if source is None or source != target["source"]:
            reasons.append("legacy_mapping_source_mismatch")
        if target["entity_id"] is None:
            reasons.append("entity_identity_unknown")
        for field in ("mark", "floor", "revision", "scope"):
            if target[field]["state"] != "observed":
                reasons.append(field + "_" + target[field]["state"])
        target_manifest = manifest[(target["source"]["document_id"], validate_sha256(target["source"]["source_sha256"]))]
        for field in ("revision", "scope"):
            expected = target_manifest[field + "_id"]
            if expected is None:
                reasons.append("manifest_" + field + "_unknown")
            elif target[field]["state"] == "observed" and expected != target[field]["value"]:
                reasons.append("manifest_" + field + "_mismatch")
        if type(raw) is dict:
            reasons.extend(_projection_reasons(raw, target, mapping["role"]))

    # The resolver instance schema has no member kind. Refuse a request that
    # could lose an incompatible legacy kind while matching on an equal mark.
    kind_comparisons = 0
    for index, mapping in by_index.items():
        if mapping["role"] != "instances":
            continue
        raw = original["observations"][index]
        member = raw.get("member") if type(raw) is dict else None
        kind = member.get("type") if type(member) is dict else None
        expected = _LEGACY_KINDS.get(kind) if type(kind) is str else None
        if expected is None:
            continue
        instance = mapping["observation"]
        for type_mapping in by_index.values():
            if type_mapping["role"] != "member_types":
                continue
            kind_comparisons += 1
            if kind_comparisons > limits.max_items:
                _fail("legacy_kind_pair_limit")
            typ = type_mapping["observation"]
            if (typ["id"] in instance["candidate_type_observation_ids"]
                    or typ["mark"]["state"] != "observed"
                    or instance["mark"]["state"] != "observed"
                    or typ["mark"]["value"] == instance["mark"]["value"]):
                if typ["member_kind"] != expected:
                    rows[index]["unresolved_reasons"].append("legacy_instance_type_kind_mismatch")

    groups = []
    for identity, indices in sorted(identity_groups.items()):
        if len(indices) < 2:
            continue
        first = indices[0]
        first_mapping = by_index[first]
        identical = all(
            rows[index]["input_digest"] == rows[first]["input_digest"]
            and by_index[index]["role"] == first_mapping["role"]
            and canonical_json(by_index[index]["observation"], limits) ==
                canonical_json(first_mapping["observation"], limits)
            for index in indices
        )
        groups.append({"kind": "explicit_observation_identity", "observation_id": identity,
                       "input_indices": indices,
                       "state": "idempotent_replay" if identical else "unresolved_identity_conflict"})
        if identical:
            for index in indices[1:]:
                rows[index]["idempotent_of_input_index"] = first
        else:
            for index in indices:
                rows[index]["unresolved_reasons"].append("observation_identity_content_conflict")

    comparisons = 0
    for first in range(len(rows)):
        if not rows[first]["tile_provenance_paths"]:
            continue
        for second in range(first + 1, len(rows)):
            comparisons += 1
            if comparisons > limits.max_items:
                _fail("legacy_overlap_pair_limit")
            if not rows[second]["tile_provenance_paths"]:
                continue
            if sources[first] is None or sources[first] != sources[second]:
                continue
            first_identity = rows[first]["idempotent_of_input_index"]
            second_identity = rows[second]["idempotent_of_input_index"]
            if (first if first_identity is None else first_identity) == (
                    second if second_identity is None else second_identity):
                continue
            left, right = boxes[first], boxes[second]
            if left is None or right is None:
                continue
            # Touching boundaries are retained as possible overlap, never proof
            # of identity. Numeric/string tile IDs are never normalized.
            if max(left[0], right[0]) <= min(left[2], right[2]) and max(left[1], right[1]) <= min(left[3], right[3]):
                groups.append({"kind": "possible_tile_overlap", "input_indices": [first, second],
                               "state": "unresolved_physical_identity"})
                for index in (first, second):
                    rows[index]["unresolved_reasons"].append("tile_physical_identity_unproven")

    request = deepcopy(base)
    for row in rows:
        row["unresolved_reasons"] = sorted(set(row["unresolved_reasons"]))
        row["transform_ready"] = not row["unresolved_reasons"]
        if row["transform_ready"] and row["idempotent_of_input_index"] is None:
            request[row["role"]].append(deepcopy(by_index[row["input_index"]]["observation"]))
    ready = bool(rows) and all(row["transform_ready"] for row in rows)
    if ready:
        resolve_drawing_correspondence(**request, limits=limits)
    artifact = {
        "bridge_version": BRIDGE_VERSION, "confirmation": "unconfirmed",
        "authority": "proposal_only", "requires_review": True,
        "geometry_status": "unavailable", "transform_ready": ready,
        "original_inputs": original, "assessments": rows, "observation_groups": groups,
        "correspondence_request": request if ready else None,
        "unresolved_reasons": [] if ready else (
            ["no_legacy_observations"] if not rows else ["legacy_transform_unresolved"]),
        "limitations": list(_LIMITATIONS),
    }
    canonical_json(artifact, limits, kind="output")
    return artifact
