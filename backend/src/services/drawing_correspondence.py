"""Pure phase4 correspondence proposals; no IO, source acquisition or adoption.

Caller-supplied manifests and evidence bind provenance only, not authorization,
freshness, OCR accuracy or human confirmation. Do not build trusted inputs from a
model response. Symbols and applicability IDs are exact opaque strings. No
revision ordering, duplicate merging, dimension equivalence, unit conversion,
axis transformation or quantity calculation is performed. Instance orientation
and type cross-section axes are independent. Unknown applicability blocks links.

Manifest revision_id and observation revision values identify an independently
established common design-release applicability set, NOT sheet-local revision
labels. scope_id similarly identifies a caller-established common scope. Equal
local labels alone cannot supply either identity. This resolver does not establish
those semantics, acquire source access, or check whether any source is current.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any

from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_json, validate_sha256, validate_unit_id,
)
from src.services.import_stage_prompts import MEMBER_TYPES, SECTION_FIELDS

SCHEMA_VERSION = "drawing-correspondence-v1"
CONTEXT_FIELDS = ("mark", "floor", "revision", "scope")
_FACT_KEYS = {"state", "value", "evidence_ids", "alternatives"}
_SOURCE_KEYS = {"document_id", "source_sha256", "page"}
_COMMON_KEYS = {"id", "entity_id", "source", *CONTEXT_FIELDS, "evidence_ids"}
_TYPE_KEYS = _COMMON_KEYS | {"member_kind", "cross_section", "section_axes"}
_INSTANCE_KEYS = _COMMON_KEYS | {
    "orientation_degrees", "grid_reference", "candidate_type_observation_ids",
}


def _fail(code: str, path: str = "$") -> None:
    raise HarnessContractError(code, path)


def _object(value: Any, keys: set[str], path: str) -> None:
    if type(value) is not dict or set(value) != keys:
        _fail("invalid_correspondence_keys", path)


def _text(value: Any, path: str) -> None:
    if type(value) is not str or not value.strip() or len(value) > 4096:
        _fail("invalid_correspondence_text", path)


def _list(value: Any, path: str) -> list:
    if type(value) is not list:
        _fail("invalid_correspondence_list", path)
    return value


def _source_key(value: dict) -> tuple[str, str]:
    return value["document_id"], validate_sha256(value["source_sha256"])


def _manifest(rows: list) -> dict:
    result = {}
    for i, row in enumerate(_list(rows, "$.source_manifest")):
        path = f"$.source_manifest[{i}]"
        _object(row, {"document_id", "source_sha256", "page_count", "revision_id", "scope_id"}, path)
        validate_unit_id(row["document_id"])
        key = _source_key(row)
        if key in result:
            _fail("duplicate_manifest_source", path)
        if type(row["page_count"]) is not int or not 1 <= row["page_count"] <= 100000:
            _fail("invalid_source_page_count", path)
        for field in ("revision_id", "scope_id"):
            if row[field] is not None:
                _text(row[field], path + "." + field)
        result[key] = row
    return result


def _source(value: Any, manifest: dict, path: str) -> None:
    _object(value, _SOURCE_KEYS, path)
    validate_unit_id(value["document_id"])
    document = manifest.get(_source_key(value))
    if document is None:
        _fail("source_not_in_manifest", path)
    if type(value["page"]) is not int or not 1 <= value["page"] <= document["page_count"]:
        _fail("invalid_source_page", path)


def _evidence(rows: list, manifest: dict) -> dict:
    registry = {}
    for i, row in enumerate(_list(rows, "$.trusted_evidence")):
        path = f"$.trusted_evidence[{i}]"
        _object(row, {"id", *_SOURCE_KEYS, "region", "text_quote"}, path)
        validate_unit_id(row["id"])
        if row["id"] in registry:
            _fail("duplicate_evidence_id", path)
        _source({k: row[k] for k in _SOURCE_KEYS}, manifest, path)
        region, quote = row["region"], row["text_quote"]
        if region is not None:
            if (type(region) is not list or len(region) != 4
                    or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in region)
                    or not region[0] < region[2] or not region[1] < region[3]):
                _fail("invalid_evidence_region", path)
        if quote is not None:
            _text(quote, path + ".text_quote")
        if region is None and quote is None:
            _fail("evidence_location_required", path)
        registry[row["id"]] = row
    return registry


def _refs(value: Any, registry: dict, path: str, *, required=False) -> set[str]:
    seen = set()
    for ref in _list(value, path):
        validate_unit_id(ref)
        if ref not in registry:
            _fail("unknown_evidence_reference", path)
        if ref in seen:
            _fail("duplicate_evidence_reference", path)
        seen.add(ref)
    if required and not seen:
        _fail("evidence_required", path)
    return seen


def _fact(value: Any, registry: dict, path: str, *, numeric=False, positive=False) -> set[str]:
    _object(value, _FACT_KEYS, path)
    state = value["state"]
    if type(state) is not str or state not in ("observed", "unknown", "conflict", "not_applicable"):
        _fail("invalid_fact_state", path)
    refs = _refs(value["evidence_ids"], registry, path, required=state != "unknown")
    alternatives = _list(value["alternatives"], path + ".alternatives")

    def check(item: Any) -> None:
        if numeric:
            if type(item) not in (int, float) or (positive and item <= 0):
                _fail("invalid_fact_number", path)
        else:
            _text(item, path)
    if state == "observed":
        check(value["value"])
    elif value["value"] is not None:
        _fail("unresolved_value_must_be_null", path)
    if state != "conflict":
        if alternatives:
            _fail("unexpected_fact_alternatives", path)
        return refs
    if len(alternatives) < 2:
        _fail("conflict_alternatives_required", path)
    covered, values = set(), []
    for alternative in alternatives:
        _object(alternative, {"value", "evidence_ids"}, path)
        check(alternative["value"])
        if alternative["value"] in values:
            _fail("duplicate_fact_alternative", path)
        values.append(alternative["value"])
        covered.update(_refs(alternative["evidence_ids"], registry, path, required=True))
    if covered != refs:
        _fail("conflict_evidence_mismatch", path)
    return refs


def _observations(rows: list, registry: dict, manifest: dict, *, role: str) -> dict:
    result = {}
    for i, row in enumerate(_list(rows, "$." + role)):
        path = f"$.{role}[{i}]"
        _object(row, _TYPE_KEYS if role == "member_types" else _INSTANCE_KEYS, path)
        validate_unit_id(row["id"])
        if row["id"] in result:
            _fail("duplicate_observation_id", path)
        if row["entity_id"] is not None:
            validate_unit_id(row["entity_id"])
        _source(row["source"], manifest, path + ".source")
        row_refs = _refs(row["evidence_ids"], registry, path, required=True)
        used = set()
        for field in CONTEXT_FIELDS:
            used.update(_fact(row[field], registry, path + "." + field))
        if role == "member_types":
            if type(row["member_kind"]) is not str or row["member_kind"] not in MEMBER_TYPES:
                _fail("invalid_member_kind", path)
            _object(row["cross_section"], set(SECTION_FIELDS), path + ".cross_section")
            for field in SECTION_FIELDS:
                used.update(_fact(row["cross_section"][field], registry, path + "." + field,
                                  numeric=True, positive=True))
            _object(row["section_axes"], {"width_axis", "depth_axis"}, path + ".section_axes")
            for field in ("width_axis", "depth_axis"):
                used.update(_fact(row["section_axes"][field], registry, path + "." + field))
        else:
            used.update(_fact(row["orientation_degrees"], registry, path + ".orientation_degrees", numeric=True))
            used.update(_fact(row["grid_reference"], registry, path + ".grid_reference"))
            for ref in _list(row["candidate_type_observation_ids"], path):
                validate_unit_id(ref)
        if not used <= row_refs:
            _fail("fact_evidence_missing_from_observation", path)
        for ref in row_refs:
            evidence = registry[ref]
            if (_source_key(evidence) != _source_key(row["source"])
                    or evidence["page"] != row["source"]["page"]):
                _fail("observation_evidence_source_mismatch", path)
        result[row["id"]] = row
    return result


def _possible_values(fact: dict) -> set[str]:
    if fact["state"] == "observed":
        return {fact["value"]}
    return {item["value"] for item in fact["alternatives"]}


def _context_reasons(row: dict, manifest: dict) -> list[str]:
    reasons = [] if row["entity_id"] is not None else ["entity_identity_unknown"]
    for field in CONTEXT_FIELDS:
        if row[field]["state"] != "observed":
            reasons.append(field + "_" + row[field]["state"])
    source = manifest[_source_key(row["source"])]
    for field, manifest_field in (("revision", "revision_id"), ("scope", "scope_id")):
        expected = source[manifest_field]
        if expected is None:
            reasons.append("manifest_" + field + "_unknown")
        elif row[field]["state"] == "observed" and row[field]["value"] != expected:
            reasons.append("manifest_" + field + "_mismatch")
    return reasons


def _review_reasons(row: dict, *, is_type: bool) -> list[str]:
    facts = {field: row[field] for field in CONTEXT_FIELDS}
    if is_type:
        facts.update({"cross_section." + k: v for k, v in row["cross_section"].items()})
        facts.update({"section_axes." + k: v for k, v in row["section_axes"].items()})
    else:
        facts.update({field: row[field] for field in ("orientation_degrees", "grid_reference")})
    return [key + "_" + fact["state"] for key, fact in facts.items()
            if fact["state"] in ("unknown", "conflict")]


def resolve_drawing_correspondence(
    member_types: list[dict], instances: list[dict], *,
    source_manifest: list[dict], trusted_evidence: list[dict],
    limits: Limits = Limits(),
) -> dict:
    """Return bounded, detached reference proposals, retaining every observation.

    Facts use phase3 state/value/evidence_ids/alternatives. An observation id
    identifies one reading; entity_id separately identifies a caller-known
    type/instance, or null. Repeated identities are never merged. Explicit
    candidate references survive including dangling/duplicate references.

    proposed means exactly one compatible observation with no potentially
    matching unresolved competitor, NEVER confirmed membership/usable quantity.
    Unknown contexts are not wildcards. This version requires exact shared scope
    IDs; it does not expand ranges or all-floor scopes.
    """
    raw = {"member_types": member_types, "instances": instances,
           "source_manifest": source_manifest, "trusted_evidence": trusted_evidence}
    canonical_json(raw, limits)
    raw = deepcopy(raw)
    manifest = _manifest(raw["source_manifest"])
    evidence = _evidence(raw["trusted_evidence"], manifest)
    types = _observations(raw["member_types"], evidence, manifest, role="member_types")
    plans = _observations(raw["instances"], evidence, manifest, role="instances")
    counts = {
        role: Counter(row["entity_id"] for row in rows.values() if row["entity_id"] is not None)
        for role, rows in (("type", types), ("instance", plans))
    }
    duplicates = [
        {"role": role, "entity_id": identity,
         "observation_ids": sorted(row["id"] for row in rows.values() if row["entity_id"] == identity)}
        for role, rows in (("type", types), ("instance", plans))
        for identity, count in sorted(counts[role].items()) if count > 1
    ]
    matches, used_types = [], set()
    pair_count = 0
    for instance_id, instance in sorted(plans.items()):
        instance_reasons = _context_reasons(instance, manifest)
        if counts["instance"].get(instance["entity_id"], 0) > 1:
            instance_reasons.append("duplicate_instance_observations")
        explicit = instance["candidate_type_observation_ids"]
        if len(explicit) != len(set(explicit)):
            instance_reasons.append("duplicate_candidate_references")
        potential = set(explicit)
        marks = _possible_values(instance["mark"])
        potential.update(identity for identity, row in types.items()
                         if not marks or not _possible_values(row["mark"])
                         or marks & _possible_values(row["mark"]))
        candidates = []
        for identity in sorted(potential):
            pair_count += 1
            if pair_count > limits.max_items:
                _fail("correspondence_pair_limit")
            row = types.get(identity)
            if row is None:
                candidates.append({"member_type_observation_id": identity, "member_type_id": None,
                                   "state": "unresolved", "reasons": ["unknown_type_reference"],
                                   "evidence_ids": []})
                continue
            used_types.add(identity)
            reasons = ["instance." + x for x in instance_reasons]
            reasons.extend("type." + x for x in _context_reasons(row, manifest))
            if counts["type"].get(row["entity_id"], 0) > 1:
                reasons.append("duplicate_type_observations")
            mismatch = []
            for field in CONTEXT_FIELDS:
                left, right = instance[field], row[field]
                if left["state"] == right["state"] == "observed" and left["value"] != right["value"]:
                    mismatch.append(field + "_mismatch")
            reasons.extend(mismatch)
            state = "incompatible" if mismatch else ("unresolved" if reasons else "compatible")
            candidates.append({
                "member_type_observation_id": identity, "member_type_id": row["entity_id"],
                "state": state, "reasons": sorted(set(reasons)),
                "evidence_ids": sorted(set(instance["evidence_ids"]) | set(row["evidence_ids"])),
            })
        eligible = [row for row in candidates if row["state"] == "compatible"]
        uncertain = [row for row in candidates if row["state"] == "unresolved"]
        reasons = list(instance_reasons)
        selected = None
        if len(eligible) == 1 and not uncertain and not reasons:
            status, selected = "proposed", eligible[0]
        elif len(eligible) > 1:
            status = "ambiguous"
            reasons.append("multiple_compatible_type_observations")
        elif uncertain or reasons:
            status = "unresolved"
            reasons.append("unresolved_applicability_or_reference")
        else:
            status = "unmatched"
            reasons.append("no_compatible_type_observation")
        review = ["human_review_required", "source_authorization_and_freshness_not_verified"]
        review.extend("instance." + reason for reason in _review_reasons(instance, is_type=False))
        for candidate in candidates:
            row = types.get(candidate["member_type_observation_id"])
            if row:
                review.extend("type." + row["id"] + "." + reason for reason in _review_reasons(row, is_type=True))
        matches.append({
            "instance_observation_id": instance_id, "instance_id": instance["entity_id"],
            "status": status, "member_type_observation_id": selected["member_type_observation_id"] if selected else None,
            "member_type_id": selected["member_type_id"] if selected else None,
            "confirmation": "unconfirmed", "requires_review": True, "geometry_status": "unavailable",
            "candidate_type_observation_ids": list(explicit),
            "candidates": candidates, "unresolved_reasons": sorted(set(reasons)),
            "review_reasons": sorted(set(review)),
        })
    result = {
        "schema_version": SCHEMA_VERSION, "confirmation": "unconfirmed",
        "authority": "proposal_only", "requires_review": True, "geometry_status": "unavailable",
        **raw, "candidates": matches,
        "duplicate_observations": duplicates,
        "unreferenced_type_observation_ids": sorted(set(types) - used_types),
    }
    canonical_json(result, limits, kind="output")
    return result
