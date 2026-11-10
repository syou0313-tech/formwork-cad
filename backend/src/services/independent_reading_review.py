"""Compare separately supplied source observations, never claim automatic rereading.

All reviewer/origin declarations are caller assertions, not authenticated proof of
independence or a human approval. Synthetic inputs are labeled explicitly. This
module does not acquire/OCR drawings, invoke models, edit inputs, persist
quantities or advance a harness. Dedicated inspect may persist its existing
invalidation/pause audit record. Source freshness is checked only at operation
boundaries, not guaranteed after return.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy

from src.services.drawing_correspondence import (
    CONTEXT_FIELDS, _evidence, _manifest, _object, _refs, _source,
    resolve_drawing_correspondence,
)
from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
from src.services.geometry_quantity_bridge import propose_geometry_quantities
from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_digest, canonical_json, validate_unit_id,
)
from src.services.import_harness_service import HarnessStateError

INPUT_VERSION = "independent-reading-observations-v1"
REVIEW_VERSION = "independent-reading-comparison-v1"
PREVIEW_VERSION = "independent-reading-review-preview-v1"
_REQUEST_KEYS = ("member_types", "instances", "source_manifest", "trusted_evidence")
_PROVENANCE_CODES = {
    "synthetic_assertions_not_independent_rereading",
    "independence_unverified",
}
LIMITATIONS = [
    "comparison_of_caller_supplied_observations_not_automatic_original_rereading",
    "origin_reviewer_and_coverage_assertions_not_authenticated",
    "matching_values_never_establish_reading_accuracy_or_human_approval",
    "no_quantity_persistence_adoption_or_harness_stage_progress",
    "source_may_change_after_final_inspect",
]


def _issue(code, *, role="review", entity_id=None, field=None, candidate=(), review=(),
           candidate_value=None, review_value=None, candidate_refs=None, review_refs=None):
    left = sorted(set(candidate_refs if candidate_refs is not None else
                      [ref for row in candidate for ref in row["evidence_ids"]]))
    right = sorted(set(review_refs if review_refs is not None else
                       [ref for row in review for ref in row["evidence_ids"]]))
    return {
        "code": code, "severity": "blocker", "role": role, "entity_id": entity_id,
        "field": field, "candidate_observation_ids": [row["id"] for row in candidate],
        "review_observation_ids": [row["id"] for row in review],
        "candidate_value": deepcopy(candidate_value), "review_value": deepcopy(review_value),
        "evidence_ids": sorted(set(left + right)),
        "evidence_refs": ([{"origin": "candidate", "evidence_id": ref} for ref in left]
                          + [{"origin": "review", "evidence_id": ref} for ref in right]),
    }


def _provenance(packet):
    if packet is None:
        return "absent"
    origin = packet["origin"]
    if origin["derived_from_candidates"] or origin["kind"] == "candidate_replay":
        return "candidate_replay"
    return ("synthetic_assertions" if origin["kind"] == "synthetic_fixture"
            else "unverified_original_source_observations")


def _validate_packet(raw, limits):
    _object(raw, {"schema_version", "correspondence_digest", "review_id", "origin",
                  *_REQUEST_KEYS, "coverage"}, "$.independent_review")
    if raw["schema_version"] != INPUT_VERSION:
        raise HarnessContractError("invalid_independent_review_schema")
    validate_unit_id(raw["review_id"])
    _object(raw["origin"], {"kind", "method", "derived_from_candidates"}, "$.origin")
    origin = raw["origin"]
    if (type(origin["kind"]) is not str or origin["kind"] not in
            ("synthetic_fixture", "original_source_observation", "candidate_replay")
            or type(origin["method"]) is not str or not origin["method"].strip()
            or len(origin["method"]) > 4096 or type(origin["derived_from_candidates"]) is not bool):
        raise HarnessContractError("invalid_review_origin")
    if type(raw["correspondence_digest"]) is not str:
        raise HarnessContractError("invalid_review_binding")
    request = {key: raw[key] for key in _REQUEST_KEYS}
    resolved = resolve_drawing_correspondence(**request, limits=limits)
    manifest = _manifest(raw["source_manifest"])
    registry = _evidence(raw["trusted_evidence"], manifest)
    if type(raw["coverage"]) is not list:
        raise HarnessContractError("invalid_review_coverage")
    pages = {}
    for index, row in enumerate(raw["coverage"]):
        path = f"$.coverage[{index}]"
        _object(row, {"document_id", "source_sha256", "page", "state", "evidence_ids"}, path)
        _source({key: row[key] for key in ("document_id", "source_sha256", "page")}, manifest, path)
        if type(row["state"]) is not str or row["state"] not in ("complete", "partial", "unknown"):
            raise HarnessContractError("invalid_review_coverage_state", path)
        _refs(row["evidence_ids"], registry, path, required=row["state"] == "complete")
        key = (row["document_id"], row["source_sha256"].lower(), row["page"])
        if key in pages:
            raise HarnessContractError("duplicate_review_coverage_page", path)
        pages[key] = row
        for ref in row["evidence_ids"]:
            evidence = registry[ref]
            if (evidence["document_id"], evidence["source_sha256"].lower(), evidence["page"]) != key:
                raise HarnessContractError("coverage_evidence_source_mismatch", path)
    # Do not expand up to 100,000 pages per manifest row into memory.
    complete = (len(pages) == sum(row["page_count"] for row in raw["source_manifest"])
                and all(row["state"] == "complete" for row in pages.values())
                and bool(raw["source_manifest"]))
    return resolved, complete


def _facts(row, role):
    result = {field: row[field] for field in CONTEXT_FIELDS}
    if role == "type":
        result.update({"cross_section." + field: fact for field, fact in row["cross_section"].items()})
        result.update({"section_axes." + field: fact for field, fact in row["section_axes"].items()})
    else:
        result.update({field: row[field] for field in ("orientation_degrees", "grid_reference")})
    return result


def _compare_rows(candidate, review, role, complete, issues):
    left, right = defaultdict(list), defaultdict(list)
    for origin, rows, grouped in (("candidate", candidate, left), ("review", review, right)):
        for row in rows:
            if row["entity_id"] is None:
                issues.append(_issue(origin + "_identity_unknown", role=role,
                                     **{origin: [row]}))
            else:
                grouped[row["entity_id"]].append(row)
            for field, fact in _facts(row, role).items():
                if fact["state"] in ("unknown", "conflict"):
                    issues.append(_issue(origin + "_field_" + fact["state"], role=role,
                                         entity_id=row["entity_id"], field=field,
                                         **{origin: [row], origin + "_value": fact,
                                            origin + "_refs": fact["evidence_ids"]}))
    for identity in sorted(set(left) | set(right)):
        a, b = left[identity], right[identity]
        common = dict(role=role, entity_id=identity, candidate=a, review=b)
        if len(a) > 1:
            issues.append(_issue("duplicate_candidate_observations", **common))
        if len(b) > 1:
            issues.append(_issue("duplicate_review_observations", **common))
        if not a:
            issues.append(_issue("missing_candidate_observation", **common))
        if not b:
            # A partial review does not justify concluding absence from the source.
            issues.append(_issue("candidate_not_observed_in_complete_review" if complete
                                 else "review_observation_unavailable", **common))
        if len(a) != 1 or len(b) != 1:
            continue
        if a[0]["source"] != b[0]["source"]:
            issues.append(_issue("observation_source_mismatch", **common,
                                 candidate_value=a[0]["source"], review_value=b[0]["source"]))
        if role == "type" and a[0]["member_kind"] != b[0]["member_kind"]:
            issues.append(_issue("member_kind_mismatch", **common, field="member_kind",
                                 candidate_value=a[0]["member_kind"], review_value=b[0]["member_kind"]))
        af, bf = _facts(a[0], role), _facts(b[0], role)
        for field in af:
            x, y = af[field], bf[field]
            code = None
            if x["state"] != y["state"]:
                code = "field_state_mismatch"
            elif x["state"] == "observed" and x["value"] != y["value"]:
                code = ("dimension_mismatch" if field.startswith("cross_section.") else
                        "orientation_mismatch" if field == "orientation_degrees" else
                        "section_axis_mismatch" if field.startswith("section_axes.") else
                        "context_mismatch")
            if code:
                issues.append(_issue(code, **common, field=field, candidate_value=x,
                                     review_value=y, candidate_refs=x["evidence_ids"],
                                     review_refs=y["evidence_ids"]))


def _display_evidence(candidate, review):
    result = []
    for origin, request in (("candidate", candidate), ("review", review)):
        if request is None:
            continue
        owners = defaultdict(list)
        for role in ("member_types", "instances"):
            for row in request[role]:
                for ref in row["evidence_ids"]:
                    owners[ref].append(row["id"])
        for evidence in request["trusted_evidence"]:
            observation_ids = sorted(set(owners[evidence["id"]]))
            result.append({
                "evidence_id": evidence["id"], "drawing_id": evidence["document_id"],
                "source_sha256": evidence["source_sha256"], "page": evidence["page"],
                "bbox": deepcopy(evidence["region"]), "text": evidence["text_quote"],
                "observation_id": observation_ids[0] if len(observation_ids) == 1 else None,
                "observation_ids": observation_ids, "origin": origin,
            })
    return result


def compare_independent_reading(correspondence_request, independent_review=None, *,
                                validated_geometry=None, limits=Limits()):
    """Return bounded source-bound assertions and contradictions, never approval.

    The independent packet must be prepared separately from model/candidate
    output. Its origin declaration is retained but cannot establish independence.
    Even an identical comparison therefore remains unresolved for human review.
    Stale bindings suppress both old observations and any quantity proposal.
    """
    canonical_json({"request": correspondence_request, "review": independent_review,
                    "geometry": validated_geometry}, limits)
    request, packet, geometry = deepcopy((correspondence_request, independent_review, validated_geometry))
    _object(request, set(_REQUEST_KEYS), "$.correspondence_request")
    correspondence = resolve_drawing_correspondence(**request, limits=limits)
    issues, reviewed, complete = [], None, False
    provenance = "absent"
    if packet is not None:
        reviewed, complete = _validate_packet(packet, limits)
        provenance = _provenance(packet)
        if (packet["correspondence_digest"] != canonical_digest(request, limits)
                or packet["source_manifest"] != request["source_manifest"]):
            return {
                "schema_version": REVIEW_VERSION, "status": "stale", "authority": "proposal_only",
                "confirmation": "unconfirmed", "adoption_permitted": False, "requires_review": True,
                "independent_rereading_verified": False, "provenance_status": provenance,
                "issues": [_issue("independent_review_binding_stale")],
                "summary": {"candidate_instances": len(request["instances"]), "review_instances": None,
                            "issue_count": 1, "comparison_status": "not_compared",
                            "independent_rereading_verified": False},
                "correspondence": None, "independent_review": None, "quantity_preview": None,
                "evidence": [], "limitations": list(LIMITATIONS),
            }
        if provenance == "candidate_replay":
            issues.append(_issue("candidate_replay_not_independent"))
        else:
            issues.append(_issue("synthetic_assertions_not_independent_rereading"
                                 if provenance == "synthetic_assertions" else "independence_unverified"))
        old_ids = {row["id"] for role in ("member_types", "instances", "trusted_evidence")
                   for row in request[role]}
        new_ids = {row["id"] for role in ("member_types", "instances", "trusted_evidence")
                   for row in packet[role]}
        if old_ids & new_ids:
            issues.append(_issue("candidate_identifiers_reused"))
        if not complete:
            issues.append(_issue("review_coverage_incomplete"))
        for role, key in (("type", "member_types"), ("instance", "instances")):
            _compare_rows(request[key], packet[key], role, complete, issues)
        # Bind the claimed type correspondence as well as individual field values.
        a = {row["instance_id"]: row for row in correspondence["candidates"]}
        b = {row["instance_id"]: row for row in reviewed["candidates"]}
        for identity in sorted(set(a) & set(b), key=lambda item: str(item)):
            x, y = a[identity], b[identity]
            if (x["status"] != "proposed" or y["status"] != "proposed"
                    or x["member_type_id"] != y["member_type_id"]):
                def related_rows(source, match):
                    rows = [row for row in source["instances"] if row["entity_id"] == identity]
                    type_ids = {item["member_type_observation_id"] for item in match["candidates"]}
                    rows.extend(row for row in source["member_types"] if row["id"] in type_ids)
                    return rows
                issues.append(_issue("type_correspondence_unresolved", role="instance",
                                     entity_id=identity, field="member_type_id",
                                     candidate=related_rows(request, x), review=related_rows(packet, y),
                                     candidate_value=x, review_value=y))
    else:
        issues.append(_issue("independent_review_not_supplied"))
    if not request["instances"] or (packet is not None and not packet["instances"]):
        issues.append(_issue("empty_instance_inventory"))
    comparison_issues = [row for row in issues if row["code"] not in _PROVENANCE_CODES]
    # Quantity computation is deliberately separate from source-reading accuracy.
    # Withhold quantities on any comparison/coverage/identity ambiguity. Purely
    # supplied provenance never authorizes adoption, even when geometry is usable.
    quantity = (propose_geometry_quantities(request, validated_geometry=geometry, limits=limits)
                if geometry is not None and not comparison_issues else None)
    result = {
        "schema_version": REVIEW_VERSION, "status": "unresolved", "authority": "proposal_only",
        "confirmation": "unconfirmed", "adoption_permitted": False, "requires_review": True,
        "independent_rereading_verified": False, "provenance_status": provenance,
        "issues": issues,
        "summary": {"candidate_instances": len(request["instances"]),
                    "review_instances": len(packet["instances"]) if packet is not None else None,
                    "issue_count": len(issues), "comparison_status":
                    "not_compared" if packet is None else "issues" if comparison_issues else "matched",
                    "independent_rereading_verified": False},
        "correspondence": correspondence, "independent_review": packet,
        "quantity_preview": quantity, "evidence": _display_evidence(request, packet),
        "limitations": list(LIMITATIONS),
    }
    canonical_json(result, limits, kind="output")
    return result


class IndependentReadingReviewService:
    """Opt-in preview through the dedicated authorized source-byte verifier."""

    def __init__(self, correspondence):
        if not isinstance(correspondence, DrawingCorrespondenceHarnessService):
            raise HarnessStateError("GUARDED_CORRESPONDENCE_SERVICE_REQUIRED")
        self.correspondence = correspondence
        self.limits = correspondence.limits

    @staticmethod
    def _usable(view):
        return (view.get("snapshot_valid") is True and view.get("checkpoint_status") == "UNCONFIRMED"
                and view.get("status") == "PENDING" and not view.get("paused") and not view.get("cancelled")
                and type(view.get("payload")) is dict
                and view.get("source_check") == "verified_current_operation")

    def _binding(self, view):
        return {**{key: view[key] for key in
                   ("session_id", "version", "generation", "status", "checkpoint_status", "request_digest")},
                "payload_digest": canonical_digest(view["payload"], self.limits, kind="output")}

    def _response(self, view, *, result=None, reason=None, binding=None):
        withheld = result is None or result["status"] == "stale"
        response = {
            "schema_version": PREVIEW_VERSION, "session_id": view["session_id"],
            "session_version": view["version"], "status": (
                "stale" if view.get("checkpoint_status") == "INVALIDATED" or
                (result is not None and result["status"] == "stale") else "unresolved"),
            "authority": "proposal_only", "confirmation": "unconfirmed", "adoption_permitted": False,
            "requires_review": True, "independent_rereading_verified": False,
            "provenance_status": result["provenance_status"] if result is not None else "absent",
            "preview": None if withheld else result,
            "unresolved_reasons": [reason] if reason else [row["code"] for row in result["issues"]],
            "source_check": view.get("source_check") if withheld else "verified_before_and_after_preview",
            "checkpoint_status": view.get("checkpoint_status"),
            "binding": binding if not withheld else None, "limitations": list(LIMITATIONS),
        }
        canonical_json(response, self.limits, kind="output")
        return response

    async def preview(self, *, session_id, organization_id, actor_id, expected_version,
                      independent_review=None, validated_geometry=None):
        canonical_json({"review": independent_review, "geometry": validated_geometry}, self.limits)
        packet, geometry = deepcopy((independent_review, validated_geometry))
        if type(expected_version) is not int or expected_version < 1:
            raise HarnessStateError("INVALID_EXPECTED_VERSION")
        context = dict(session_id=session_id, organization_id=organization_id, actor_id=actor_id)
        before = await self.correspondence.inspect(**context)
        if not self._usable(before):
            return self._response(before, reason="correspondence_snapshot_unavailable")
        if before["version"] != expected_version:
            raise HarnessStateError("VERSION_CONFLICT")
        binding = self._binding(before)
        request = {key: deepcopy(before["payload"][key]) for key in _REQUEST_KEYS}
        if canonical_digest(request, self.limits) != before["request_digest"]:
            raise HarnessStateError("INDEPENDENT_REVIEW_BINDING_MISMATCH")
        result = compare_independent_reading(request, packet, validated_geometry=geometry, limits=self.limits)
        if result["correspondence"] is not None and result["correspondence"] != before["payload"]:
            raise HarnessStateError("INDEPENDENT_REVIEW_REPLAY_MISMATCH")
        after = await self.correspondence.inspect(**context)
        if not self._usable(after) or self._binding(after) != binding:
            return self._response(after, reason="correspondence_changed_during_independent_review")
        return self._response(after, result=result, binding=binding)

