"""Synthetic observations written separately from candidate values; no model/real source IO."""
from copy import deepcopy

import pytest

from src.services import independent_reading_review as review
from src.services.import_harness_contract import HarnessContractError, Limits, canonical_digest
from src.services.import_harness_service import HarnessStateError

from test_drawing_correspondence import fixture as correspondence_fixture


def fixture():
    request = correspondence_fixture()
    # These review assertions are explicit fixture literals, not a transformation
    # of candidate values. They exercise comparison, not actual drawing reading.
    def fact(value=None, *, state=None, source="read-type"):
        return {"state": state or ("observed" if value is not None else "not_applicable"),
                "value": value, "evidence_ids": [source], "alternatives": []}
    type_source = {"document_id": "schedule", "source_sha256": "a"*64, "page": 1}
    plan_source = {"document_id": "plan", "source_sha256": "b"*64, "page": 2}
    context = {"mark": "F2", "floor": "1F", "revision": "design-release-1", "scope": "building-A"}
    evidence = [
        {"id": "read-type", **type_source, "region": [.2, .2, .7, .7],
         "text_quote": "Synthetic original assertion F2 width 800 depth 1600 thickness 450 mm"},
        {"id": "read-plan", **plan_source, "region": [.25, .25, .75, .75],
         "text_quote": "Synthetic original assertion X1/Y1 F2 orientation 90 degrees"},
        {"id": "read-schedule-blank", "document_id": "schedule", "source_sha256": "a"*64,
         "page": 2, "region": [0, 0, 1, 1], "text_quote": "Synthetic blank schedule page"},
        {"id": "read-plan-blank", "document_id": "plan", "source_sha256": "b"*64,
         "page": 1, "region": [0, 0, 1, 1], "text_quote": "Synthetic blank plan page"},
    ]
    packet = {
        "schema_version": review.INPUT_VERSION, "correspondence_digest": canonical_digest(request),
        "review_id": "synthetic-review-1",
        "origin": {"kind": "synthetic_fixture", "method": "literal_synthetic_assertions",
                   "derived_from_candidates": False},
        "source_manifest": [
            {"document_id": "schedule", "source_sha256": "a"*64, "page_count": 2,
             "revision_id": "design-release-1", "scope_id": "building-A"},
            {"document_id": "plan", "source_sha256": "b"*64, "page_count": 2,
             "revision_id": "design-release-1", "scope_id": "building-A"},
        ],
        "trusted_evidence": evidence,
        "member_types": [{
            "id": "read-type-1", "entity_id": "type-F2", "source": type_source,
            **{key: fact(value) for key, value in context.items()}, "evidence_ids": ["read-type"],
            "member_kind": "foundation",
            "cross_section": {"width_mm": fact(800), "depth_mm": fact(1600),
                              "thickness_mm": fact(450), "diameter_mm": fact()},
            "section_axes": {"width_axis": fact("local-width"), "depth_axis": fact("local-depth")},
        }],
        "instances": [{
            "id": "read-instance-1", "entity_id": "foundation-at-X1-Y1", "source": plan_source,
            **{key: fact(value, source="read-plan") for key, value in context.items()},
            "evidence_ids": ["read-plan"], "orientation_degrees": fact(90, source="read-plan"),
            "grid_reference": fact("X1/Y1", source="read-plan"),
            "candidate_type_observation_ids": ["read-type-1"],
        }],
        "coverage": [
            {**{key: row[key] for key in ("document_id", "source_sha256", "page")},
             "state": "complete", "evidence_ids": [row["id"]]} for row in evidence
        ],
    }
    return request, packet


def codes(result):
    return {item["code"] for item in result["issues"]}


def test_literal_match_is_still_unverified_unapproved_and_preserves_all_evidence():
    request, packet = fixture()
    original = deepcopy((request, packet))
    result = review.compare_independent_reading(request, packet)
    assert result["summary"]["comparison_status"] == "matched"
    assert result["status"] == "unresolved"
    assert result["provenance_status"] == "synthetic_assertions"
    assert result["independent_rereading_verified"] is False
    assert result["adoption_permitted"] is False
    assert result["confirmation"] == "unconfirmed"
    assert result["quantity_preview"] is None
    assert codes(result) == {"synthetic_assertions_not_independent_rereading"}
    assert result["independent_review"] == packet
    assert len(result["evidence"]) == 6
    assert (request, packet) == original
    result["independent_review"]["instances"][0]["mark"]["value"] = "changed"
    assert (request, packet) == original


def test_origin_assertion_cannot_become_authenticated():
    request, packet = fixture()
    packet["origin"].update(kind="original_source_observation", method="manual source observation")
    result = review.compare_independent_reading(request, packet)
    assert result["provenance_status"] == "unverified_original_source_observations"
    assert codes(result) == {"independence_unverified"}
    assert not result["independent_rereading_verified"]


@pytest.mark.parametrize("field,value,code", [
    ("width_mm", 801, "dimension_mismatch"), ("depth_mm", 800, "dimension_mismatch"),
    ("thickness_mm", 451, "dimension_mismatch"),
])
def test_dimensions_are_compared_per_field_without_axis_swap(field, value, code):
    request, packet = fixture()
    packet["member_types"][0]["cross_section"][field]["value"] = value
    result = review.compare_independent_reading(request, packet)
    issue = next(item for item in result["issues"] if item["code"] == code)
    assert issue["field"] == "cross_section." + field
    assert issue["evidence_refs"] == [{"origin": "candidate", "evidence_id": "ev-type"},
                                      {"origin": "review", "evidence_id": "read-type"}]
    assert result["quantity_preview"] is None


@pytest.mark.parametrize("field,value,code", [
    ("orientation_degrees", 270, "orientation_mismatch"),
    ("orientation_degrees", 450, "orientation_mismatch"),
    ("grid_reference", "X2/Y1", "context_mismatch"),
    ("mark", "F2A", "context_mismatch"), ("floor", "2F", "context_mismatch"),
    ("revision", "design-release-2", "context_mismatch"), ("scope", "building-B", "context_mismatch"),
])
def test_instance_contradictions(field, value, code):
    request, packet = fixture()
    packet["instances"][0][field]["value"] = value
    result = review.compare_independent_reading(request, packet)
    assert code in codes(result)
    assert result["summary"]["comparison_status"] == "issues"


@pytest.mark.parametrize("origin", ["candidate", "review"])
@pytest.mark.parametrize("state", ["unknown", "conflict", "not_applicable"])
def test_unresolved_facts_never_fall_back_to_other_value(origin, state):
    request, packet = fixture()
    row = (request if origin == "candidate" else packet)["instances"][0]
    fact = row["orientation_degrees"]
    fact.update(state=state, value=None)
    if state == "conflict":
        fact["alternatives"] = [{"value": value, "evidence_ids": fact["evidence_ids"]} for value in (90, 180)]
    packet["correspondence_digest"] = canonical_digest(request)
    result = review.compare_independent_reading(request, packet)
    assert "field_state_mismatch" in codes(result)
    if state != "not_applicable":
        assert origin + "_field_" + state in codes(result)
    assert result["quantity_preview"] is None


def test_unknown_on_both_sides_still_blocks():
    request, packet = fixture()
    for obj in (request, packet):
        obj["instances"][0]["orientation_degrees"].update(state="unknown", value=None)
    packet["correspondence_digest"] = canonical_digest(request)
    result = review.compare_independent_reading(request, packet)
    assert {"candidate_field_unknown", "review_field_unknown"} <= codes(result)


@pytest.mark.parametrize("origin", ["candidate", "review"])
def test_duplicate_physical_entities_are_never_merged(origin):
    request, packet = fixture()
    rows = (request if origin == "candidate" else packet)["instances"]
    duplicate = deepcopy(rows[0])
    duplicate["id"] += "-duplicate"
    rows.append(duplicate)
    packet["correspondence_digest"] = canonical_digest(request)
    result = review.compare_independent_reading(request, packet)
    assert "duplicate_" + origin + "_observations" in codes(result)
    assert len(result["independent_review"]["instances"]) == len(packet["instances"])


def test_source_observation_missing_from_candidate_is_reported():
    request, packet = fixture()
    request["instances"] = []
    packet["correspondence_digest"] = canonical_digest(request)
    result = review.compare_independent_reading(request, packet)
    assert {"missing_candidate_observation", "empty_instance_inventory"} <= codes(result)
    assert result["quantity_preview"] is None


@pytest.mark.parametrize("coverage", ["complete", "partial", "unknown", "missing"])
def test_missing_review_cannot_claim_source_absence_without_all_pages(coverage):
    request, packet = fixture()
    packet["instances"] = []
    if coverage == "missing":
        packet["coverage"].pop()
    else:
        packet["coverage"][-1]["state"] = coverage
    result = review.compare_independent_reading(request, packet)
    expected = ("candidate_not_observed_in_complete_review" if coverage == "complete"
                else "review_observation_unavailable")
    assert expected in codes(result)
    assert ("candidate_not_observed_in_complete_review" in codes(result)) == (coverage == "complete")


def test_stale_review_binding_hides_all_old_data():
    request, packet = fixture()
    packet["correspondence_digest"] = "0"*64
    result = review.compare_independent_reading(request, packet)
    assert result["status"] == "stale"
    assert result["summary"]["comparison_status"] == "not_compared"
    assert result["independent_review"] is result["correspondence"] is result["quantity_preview"] is None
    assert result["evidence"] == []


def test_candidate_copy_declaration_blocks_independent_geometry():
    request, packet = fixture()
    packet["origin"]["derived_from_candidates"] = True
    result = review.compare_independent_reading(request, packet)
    assert result["provenance_status"] == "candidate_replay"
    assert "candidate_replay_not_independent" in codes(result)


def test_reused_identifiers_block_without_dropping_originals():
    request, packet = fixture()
    packet["instances"][0]["id"] = request["instances"][0]["id"]
    result = review.compare_independent_reading(request, packet)
    assert "candidate_identifiers_reused" in codes(result)
    assert len(result["evidence"]) == 6


@pytest.mark.parametrize("mutation,code", [
    ("coverage_cross_page", "coverage_evidence_source_mismatch"),
    ("coverage_duplicate", "duplicate_review_coverage_page"),
    ("coverage_no_evidence", "evidence_required"),
    ("observation_cross_page", "observation_evidence_source_mismatch"),
])
def test_source_grounding_is_enforced(mutation, code):
    request, packet = fixture()
    if mutation == "coverage_cross_page":
        packet["coverage"][0]["evidence_ids"] = ["read-schedule-blank"]
    elif mutation == "coverage_duplicate":
        packet["coverage"].append(deepcopy(packet["coverage"][0]))
    elif mutation == "coverage_no_evidence":
        packet["coverage"][0]["evidence_ids"] = []
    else:
        packet["instances"][0]["source"]["page"] = 1
    with pytest.raises(HarnessContractError, match=code):
        review.compare_independent_reading(request, packet)


def test_absent_review_and_empty_inventory_are_not_zero_or_success():
    request, _ = fixture()
    result = review.compare_independent_reading(request)
    assert result["summary"]["review_instances"] is None
    assert result["summary"]["comparison_status"] == "not_compared"
    assert result["quantity_preview"] is None
    assert codes(result) == {"independent_review_not_supplied"}


def test_bounded_output_and_invalid_service():
    with pytest.raises(HarnessContractError):
        review.compare_independent_reading(*fixture(), limits=Limits(max_input_bytes=100))
    with pytest.raises(HarnessStateError, match="GUARDED_CORRESPONDENCE_SERVICE_REQUIRED"):
        review.IndependentReadingReviewService(object())



def test_unresolved_type_correspondence_keeps_original_observation_links():
    request, packet = fixture()
    packet["member_types"][0]["mark"]["value"] = "F2A"
    result = review.compare_independent_reading(request, packet)
    issue = next(row for row in result["issues"] if row["code"] == "type_correspondence_unresolved")
    assert set(issue["candidate_observation_ids"]) == {"instance-observation-1", "type-observation-1"}
    assert set(issue["review_observation_ids"]) == {"read-instance-1", "read-type-1"}
    assert {tuple(row.values()) for row in issue["evidence_refs"]} == {
        ("candidate", "ev-type"), ("candidate", "ev-instance"),
        ("review", "read-type"), ("review", "read-plan"),
    }
