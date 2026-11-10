"""Independent synthetic phase6 safety cases. No product-derived expected facts.

No real drawings, model calls, approvals, database or production writes are used.
The wrapper tests mock inspections explicitly and do not establish DB authorization.
"""
from copy import deepcopy
from unittest.mock import AsyncMock
import asyncio

import pytest

from src.services import independent_reading_review as subject
from src.services.drawing_correspondence import resolve_drawing_correspondence
from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
from src.services.import_harness_contract import HarnessContractError, Limits, canonical_digest
from src.services.import_harness_service import HarnessStateError


SHA = "6" * 64


def _fact(value=None, *, state=None, page=1, prefix="c"):
    return {"state": state or ("not_applicable" if value is None else "observed"),
            "value": value, "evidence_ids": [f"{prefix}-e{page}"], "alternatives": []}


def _reading(prefix):
    source = lambda page: {"document_id": "synthetic-drawing", "source_sha256": SHA, "page": page}
    def context(page):
        return {key: _fact(value, page=page, prefix=prefix) for key, value in
                (("mark", "B7"), ("floor", "2F"), ("revision", "release-A"), ("scope", "scope-A"))}
    return {
        "source_manifest": [{"document_id": "synthetic-drawing", "source_sha256": SHA,
                             "page_count": 3, "revision_id": "release-A", "scope_id": "scope-A"}],
        "trusted_evidence": [
            {"id": f"{prefix}-e{page}", **source(page), "region": [.1, .2, .8, .9],
             "text_quote": f"SYNTHETIC page {page}: B7 400 x 700; 2F; X2/Y3."}
            for page in (1, 2, 3)],
        "member_types": [{"id": f"{prefix}-type", "entity_id": "type-B7", "source": source(1),
                          **context(1), "evidence_ids": [f"{prefix}-e1"], "member_kind": "beam",
                          "cross_section": {key: _fact(value, prefix=prefix) for key, value in
                                            (("width_mm", 400), ("depth_mm", 700),
                                             ("thickness_mm", None), ("diameter_mm", None))},
                          "section_axes": {"width_axis": _fact("section-x", prefix=prefix),
                                           "depth_axis": _fact("section-y", prefix=prefix)}}],
        "instances": [{"id": f"{prefix}-instance", "entity_id": "physical-B7-1", "source": source(2),
                       **context(2), "evidence_ids": [f"{prefix}-e2"],
                       "orientation_degrees": _fact(90, page=2, prefix=prefix),
                       "grid_reference": _fact("X2/Y3", page=2, prefix=prefix),
                       "candidate_type_observation_ids": [f"{prefix}-type"]}],
    }


def _case():
    request, reading = _reading("c"), _reading("r")
    packet = {
        "schema_version": subject.INPUT_VERSION, "correspondence_digest": canonical_digest(request),
        "review_id": "synthetic-review", "origin": {"kind": "synthetic_fixture",
            "method": "Independent literal fixture, not copied candidate output", "derived_from_candidates": False},
        **reading,
        "coverage": [{"document_id": "synthetic-drawing", "source_sha256": SHA, "page": page,
                      "state": "complete", "evidence_ids": [f"r-e{page}"]} for page in (1, 2, 3)],
    }
    return request, packet


def _run(request, packet):
    return subject.compare_independent_reading(request, packet)


def _codes(result):
    return {row["code"] for row in result["issues"]}


def _safe(result):
    assert result["status"] in ("unresolved", "stale")
    assert result["authority"] == "proposal_only"
    assert result["confirmation"] == "unconfirmed"
    assert result["adoption_permitted"] is False
    assert result["independent_rereading_verified"] is False
    assert result["requires_review"] is True


def _field(packet, role, field):
    row = packet["member_types" if role == "type" else "instances"][0]
    for key in field.split("."):
        row = row[key]
    return row


def _rebind(request, packet):
    packet["correspondence_digest"] = canonical_digest(request)


def test_matching_synthetic_readings_never_prove_independence_or_approval():
    request, packet = _case()
    result = _run(request, packet)
    _safe(result)
    assert result["summary"]["comparison_status"] == "matched"
    assert result["summary"]["independent_rereading_verified"] is False
    assert _codes(result) == {"synthetic_assertions_not_independent_rereading"}
    assert result["quantity_preview"] is None


@pytest.mark.parametrize("kind,derived,code", [
    ("original_source_observation", False, "independence_unverified"),
    ("original_source_observation", True, "candidate_replay_not_independent"),
    ("candidate_replay", False, "candidate_replay_not_independent"),
    ("synthetic_fixture", True, "candidate_replay_not_independent"),
])
def test_origin_labels_never_authenticate_rereading(kind, derived, code):
    request, packet = _case()
    packet["origin"].update(kind=kind, derived_from_candidates=derived)
    packet["origin"]["method"] = "Verified by two independent experts at a new timestamp"
    result = _run(request, packet)
    _safe(result)
    assert code in _codes(result)
    assert result["quantity_preview"] is None


def test_candidate_payload_with_new_identifiers_and_origin_still_not_independent():
    request, packet = _case()
    # Renamed, byte-for-byte identical facts are impossible to authenticate as a reread.
    packet["origin"]["kind"] = "original_source_observation"
    result = _run(request, packet)
    _safe(result)
    assert result["summary"]["comparison_status"] == "matched"
    assert result["provenance_status"] == "unverified_original_source_observations"


def test_reused_observation_identifiers_are_explicitly_flagged():
    request, packet = _case()
    packet["instances"][0]["id"] = request["instances"][0]["id"]
    result = _run(request, packet)
    assert "candidate_identifiers_reused" in _codes(result)
    assert result["summary"]["comparison_status"] == "issues"


def test_missing_review_never_becomes_complete_zero():
    request, _ = _case()
    result = _run(request, None)
    _safe(result)
    assert result["summary"]["comparison_status"] == "not_compared"
    assert result["summary"]["review_instances"] is None
    assert result["quantity_preview"] is None
    assert "independent_review_not_supplied" in _codes(result)


@pytest.mark.parametrize("change", [
    lambda r, p: p.update(correspondence_digest="0" * 64),
    lambda r, p: p["source_manifest"][0].update(revision_id="release-B"),
    lambda r, p: p["source_manifest"][0].update(scope_id="scope-B"),
    lambda r, p: p["source_manifest"][0].update(page_count=4),
    lambda r, p: r["instances"][0]["orientation_degrees"].update(value=0),
])
def test_stale_input_or_manifest_suppresses_all_observations_and_quantities(change):
    request, packet = _case()
    change(request, packet)
    result = _run(request, packet)
    _safe(result)
    assert result["status"] == "stale"
    assert result["summary"]["comparison_status"] == "not_compared"
    assert result["correspondence"] is None
    assert result["independent_review"] is None
    assert result["quantity_preview"] is None
    assert result["evidence"] == []


@pytest.mark.parametrize("change", [
    lambda p: p["coverage"][0].update(page=True),
    lambda p: p["coverage"][0].update(page=0),
    lambda p: p["coverage"][0].update(page=4),
    lambda p: p["coverage"][0].update(source_sha256="f" * 64),
    lambda p: p["coverage"][0].update(document_id="other-drawing"),
    lambda p: p["coverage"][0].update(evidence_ids=["r-e2"]),
    lambda p: p["coverage"][0].update(evidence_ids=[]),
    lambda p: p["coverage"].append(deepcopy(p["coverage"][0])),
    lambda p: p["trusted_evidence"][0].update(page=2),
    lambda p: p["instances"][0]["source"].update(page=1),
    lambda p: p["instances"][0]["orientation_degrees"].update(evidence_ids=["r-e1"]),
    lambda p: p["origin"].update(derived_from_candidates="false"),
    lambda p: p["origin"].update(kind="verified_original"),
    lambda p: p.update(confirmation="confirmed"),
])
def test_invalid_source_field_coverage_and_origin_bindings_rejected(change):
    request, packet = _case()
    change(packet)
    with pytest.raises(HarnessContractError):
        _run(request, packet)


@pytest.mark.parametrize("coverage", ["partial", "unknown", "missing"])
def test_partial_page_coverage_cannot_assert_candidate_absence_from_original(coverage):
    request, packet = _case()
    packet["instances"] = []
    if coverage == "missing":
        packet["coverage"].pop()  # Even a blank third page must be accounted for.
    else:
        packet["coverage"][2]["state"] = coverage
    result = _run(request, packet)
    codes = _codes(result)
    assert "review_coverage_incomplete" in codes
    assert "review_observation_unavailable" in codes
    assert "candidate_not_observed_in_complete_review" not in codes
    assert result["quantity_preview"] is None


def test_complete_review_absence_is_issue_not_silent_deletion():
    request, packet = _case()
    packet["instances"] = []
    result = _run(request, packet)
    assert "candidate_not_observed_in_complete_review" in _codes(result)
    assert len(result["correspondence"]["instances"]) == 1
    assert result["summary"]["candidate_instances"] == 1
    assert result["quantity_preview"] is None


def test_extra_review_instance_is_possible_candidate_omission_not_automatic_addition():
    request, packet = _case()
    extra = deepcopy(packet["instances"][0])
    extra.update(id="r-extra", entity_id="physical-B7-2")
    packet["instances"].append(extra)
    result = _run(request, packet)
    assert "missing_candidate_observation" in _codes(result)
    assert len(result["correspondence"]["instances"]) == 1
    assert result["summary"]["review_instances"] == 2


@pytest.mark.parametrize("side", ["candidate", "review"])
@pytest.mark.parametrize("role,key", [("instance", "instances"), ("type", "member_types")])
def test_duplicate_identity_not_merged_or_hidden(side, role, key):
    request, packet = _case()
    target = request if side == "candidate" else packet
    extra = deepcopy(target[key][0])
    extra["id"] += "-duplicate"
    target[key].append(extra)
    _rebind(request, packet)
    result = _run(request, packet)
    issue = next(i for i in result["issues"] if i["code"] == f"duplicate_{side}_observations")
    assert issue["role"] == role
    assert len(issue[f"{side}_observation_ids"]) == 2
    assert result["quantity_preview"] is None


@pytest.mark.parametrize("side", ["candidate", "review"])
@pytest.mark.parametrize("role,key", [("instance", "instances"), ("type", "member_types")])
def test_unknown_identity_cannot_be_matched_by_similar_symbol(side, role, key):
    request, packet = _case()
    target = request if side == "candidate" else packet
    target[key][0]["entity_id"] = None
    _rebind(request, packet)
    result = _run(request, packet)
    assert f"{side}_identity_unknown" in _codes(result)
    assert result["summary"]["comparison_status"] == "issues"


@pytest.mark.parametrize("role,field,value,code", [
    ("type", "cross_section.width_mm", 401, "dimension_mismatch"),
    ("type", "cross_section.depth_mm", 701, "dimension_mismatch"),
    ("type", "section_axes.width_axis", "section-y", "section_axis_mismatch"),
    ("type", "section_axes.depth_axis", "world-x", "section_axis_mismatch"),
    ("instance", "orientation_degrees", 450, "orientation_mismatch"),
    ("instance", "orientation_degrees", -270, "orientation_mismatch"),
    ("instance", "grid_reference", "X3/Y2", "context_mismatch"),
    ("instance", "mark", "B7A", "context_mismatch"),
    ("instance", "floor", "3F", "context_mismatch"),
    ("instance", "revision", "release-B", "context_mismatch"),
    ("instance", "scope", "scope-B", "context_mismatch"),
])
def test_dimension_orientation_axis_context_discrepancies_preserve_both_values(role, field, value, code):
    request, packet = _case()
    original = deepcopy(_field(request, role, field))
    _field(packet, role, field)["value"] = value
    result = _run(request, packet)
    issue = next(i for i in result["issues"] if i["code"] == code and i["field"] == field)
    assert issue["candidate_value"] == original
    assert issue["review_value"] == _field(packet, role, field)
    assert {ref["origin"] for ref in issue["evidence_refs"]} == {"candidate", "review"}
    assert result["quantity_preview"] is None


@pytest.mark.parametrize("side", ["candidate", "review"])
@pytest.mark.parametrize("role,field", [
    ("type", "cross_section.width_mm"), ("type", "section_axes.width_axis"),
    ("instance", "orientation_degrees"), ("instance", "grid_reference"), ("instance", "floor"),
])
def test_unknown_fields_remain_null_not_zero_or_confirmed(side, role, field):
    request, packet = _case()
    target = request if side == "candidate" else packet
    fact = _field(target, role, field)
    fact.update(state="unknown", value=None, alternatives=[])
    _rebind(request, packet)
    result = _run(request, packet)
    _safe(result)
    issue = next(i for i in result["issues"] if i["code"] == f"{side}_field_unknown" and i["field"] == field)
    assert issue[f"{side}_value"]["value"] is None
    assert "field_state_mismatch" in _codes(result)
    assert result["quantity_preview"] is None


def test_conflicting_dimension_preserves_alternatives_even_when_one_matches_candidate():
    request, packet = _case()
    fact = packet["member_types"][0]["cross_section"]["width_mm"]
    fact.update(state="conflict", value=None,
                alternatives=[{"value": value, "evidence_ids": ["r-e1"]} for value in (400, 450)])
    result = _run(request, packet)
    issue = next(i for i in result["issues"] if i["code"] == "review_field_conflict")
    assert issue["review_value"] == fact
    assert issue["review_value"]["value"] is None
    assert result["quantity_preview"] is None


def test_not_applicable_is_not_known_zero_or_missing_value():
    request, packet = _case()
    fact = packet["member_types"][0]["cross_section"]["diameter_mm"]
    fact.update(state="unknown", value=None)
    result = _run(request, packet)
    issue = next(i for i in result["issues"] if i["code"] == "field_state_mismatch")
    assert issue["candidate_value"]["state"] == "not_applicable"
    assert issue["review_value"]["state"] == "unknown"


def test_source_page_mismatch_not_hidden_by_equal_values():
    request, packet = _case()
    row = packet["instances"][0]
    row["source"]["page"] = 3
    row["evidence_ids"] = ["r-e3"]
    for fact in [row[key] for key in ("mark", "floor", "revision", "scope", "orientation_degrees", "grid_reference")]:
        fact["evidence_ids"] = ["r-e3"]
    result = _run(request, packet)
    assert "observation_source_mismatch" in _codes(result)
    assert result["summary"]["comparison_status"] == "issues"


def test_inputs_and_returned_observations_are_detached():
    request, packet = _case()
    before = deepcopy((request, packet))
    result = _run(request, packet)
    assert (request, packet) == before
    result["correspondence"]["instances"][0]["orientation_degrees"]["value"] = 999
    result["independent_review"]["instances"][0]["orientation_degrees"]["value"] = 888
    assert (request, packet) == before


def _service(request, before_change=None, after_change=None):
    view = {"session_id": "synthetic-session", "version": 1, "generation": 1,
            "status": "PENDING", "checkpoint_status": "UNCONFIRMED", "paused": False,
            "cancelled": False, "snapshot_valid": True, "source_check": "verified_current_operation",
            "payload": resolve_drawing_correspondence(**request), "request_digest": canonical_digest(request)}
    before, after = deepcopy(view), deepcopy(view)
    if before_change:
        before_change(before)
    if after_change:
        after_change(after)
    guarded = object.__new__(DrawingCorrespondenceHarnessService)
    guarded.limits = Limits()
    guarded.inspect = AsyncMock(side_effect=[before, after])
    return subject.IndependentReadingReviewService(guarded), guarded


def _preview(service, packet, version=1):
    return asyncio.run(service.preview(session_id="synthetic-session", organization_id="synthetic-org",
        actor_id="synthetic-actor", expected_version=version, independent_review=packet))


def test_wrapper_checks_identical_authorization_context_twice_without_mutations():
    request, packet = _case()
    service, guarded = _service(request)
    result = _preview(service, packet)
    _safe(result)
    assert result["preview"]["summary"]["comparison_status"] == "matched"
    assert result["source_check"] == "verified_before_and_after_preview"
    assert guarded.inspect.await_count == 2
    assert guarded.inspect.await_args_list[0] == guarded.inspect.await_args_list[1]
    assert guarded.inspect.await_args.kwargs == {"session_id": "synthetic-session",
        "organization_id": "synthetic-org", "actor_id": "synthetic-actor"}


@pytest.mark.parametrize("change", [
    lambda v: v.update(snapshot_valid=False, payload=None),
    lambda v: v.update(paused=True), lambda v: v.update(cancelled=True),
    lambda v: v.update(checkpoint_status="INVALIDATED"),
    lambda v: v.update(status="APPLIED"), lambda v: v.update(source_check="not_checked"),
])
def test_unusable_checkpoint_exposes_no_comparison(change):
    request, packet = _case()
    service, guarded = _service(request, before_change=change)
    result = _preview(service, packet)
    _safe(result)
    assert result["preview"] is None
    assert result["binding"] is None
    assert guarded.inspect.await_count == 1


@pytest.mark.parametrize("change", [
    lambda v: v.update(version=2), lambda v: v.update(generation=2),
    lambda v: v.update(paused=True), lambda v: v.update(cancelled=True),
    lambda v: v.update(status="APPLIED"), lambda v: v.update(checkpoint_status="INVALIDATED"),
    lambda v: v.update(snapshot_valid=False, payload=None),
    lambda v: v.update(source_check="not_checked"),
    lambda v: v.update(request_digest="0" * 64),
    lambda v: v["payload"]["candidates"][0].update(confirmation="confirmed"),
])
def test_inputs_sources_pause_or_checkpoint_change_during_work_hide_entire_result(change):
    request, packet = _case()
    service, guarded = _service(request, after_change=change)
    result = _preview(service, packet)
    _safe(result)
    assert result["preview"] is None
    assert result["binding"] is None
    assert result["unresolved_reasons"] == ["correspondence_changed_during_independent_review"]
    assert guarded.inspect.await_count == 2


@pytest.mark.parametrize("version", [True, False, 0, -1, 1.0, "1", None])
def test_wrapper_invalid_versions_rejected_without_inspection(version):
    request, packet = _case()
    service, guarded = _service(request)
    with pytest.raises(HarnessStateError, match="INVALID_EXPECTED_VERSION"):
        _preview(service, packet, version=version)
    assert guarded.inspect.await_count == 0


def test_wrapper_wrong_version_or_binding_never_returns_old_result():
    request, packet = _case()
    service, guarded = _service(request)
    with pytest.raises(HarnessStateError, match="VERSION_CONFLICT"):
        _preview(service, packet, version=2)
    assert guarded.inspect.await_count == 1
    service, guarded = _service(request, before_change=lambda v: v.update(request_digest="0" * 64))
    with pytest.raises(HarnessStateError, match="INDEPENDENT_REVIEW_BINDING_MISMATCH"):
        _preview(service, packet)


def test_wrapper_stale_review_packet_discards_even_candidate_evidence():
    request, packet = _case()
    packet["correspondence_digest"] = "0" * 64
    service, guarded = _service(request)
    result = _preview(service, packet)
    assert result["status"] == "stale"
    assert result["preview"] is None
    assert result["binding"] is None
    assert guarded.inspect.await_count == 2



def test_shared_source_evidence_preserves_all_owners_without_duplicate_display_keys():
    request, packet = _case()
    for target, prefix in ((request, "c"), (packet, "r")):
        row = deepcopy(target["instances"][0])
        row.update(id=prefix + "-instance-other", entity_id="physical-B7-2")
        target["instances"].append(row)
    _rebind(request, packet)
    result = _run(request, packet)
    keys = [(item["origin"], item["evidence_id"]) for item in result["evidence"]]
    assert len(keys) == len(set(keys))
    for origin, prefix in (("candidate", "c"), ("review", "r")):
        item = next(e for e in result["evidence"] if e["origin"] == origin and e["evidence_id"] == prefix + "-e2")
        assert item["observation_id"] is None
        assert item["observation_ids"] == [prefix + "-instance", prefix + "-instance-other"]
    assert result["summary"]["comparison_status"] == "matched"


@pytest.mark.parametrize("change", [
    lambda p: p["origin"].update(derived_from_candidates=True),
    lambda p: p["coverage"].pop(),
    lambda p: p["member_types"][0]["cross_section"]["width_mm"].update(value=405),
    lambda p: p["instances"][0].update(entity_id=None),
    lambda p: p["instances"][0]["orientation_degrees"].update(state="unknown", value=None),
    lambda p: p.update(instances=[]),
])
def test_any_comparison_issue_prevents_even_invoking_quantity_engine(monkeypatch, change):
    request, packet = _case()
    change(packet)
    def forbidden(*args, **kwargs):
        raise AssertionError("Quantity engine must not be invoked for ambiguous comparison")
    monkeypatch.setattr(subject, "propose_geometry_quantities", forbidden)
    result = subject.compare_independent_reading(request, packet, validated_geometry={})
    _safe(result)
    assert result["quantity_preview"] is None


def test_missing_review_never_invokes_quantity_engine(monkeypatch):
    request, _ = _case()
    def forbidden(*args, **kwargs):
        raise AssertionError("Missing review cannot supply independent quantity inputs")
    monkeypatch.setattr(subject, "propose_geometry_quantities", forbidden)
    result = subject.compare_independent_reading(request, None, validated_geometry={})
    assert result["quantity_preview"] is None


def test_matching_geometry_proposal_does_not_upgrade_reading_or_adoption(monkeypatch):
    request, packet = _case()
    calls = []
    def proposal(request_value, *, validated_geometry, limits):
        calls.append((deepcopy(request_value), deepcopy(validated_geometry)))
        return {"status": "ready_for_review", "authority": "proposal_only", "confirmation": "unconfirmed",
                "totals": {"formwork_area_m2": 12.34, "concrete_volume_m3": 5.678}}
    monkeypatch.setattr(subject, "propose_geometry_quantities", proposal)
    geometry = {"explicit_synthetic_marker": "never generated from match"}
    result = subject.compare_independent_reading(request, packet, validated_geometry=geometry)
    _safe(result)
    assert calls == [(request, geometry)]
    assert result["quantity_preview"]["totals"]["formwork_area_m2"] == 12.34
    assert result["independent_rereading_verified"] is False

