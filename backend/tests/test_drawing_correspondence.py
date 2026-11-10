"""Pure synthetic correspondence tests; never read diagrams, ORM or providers."""
from copy import deepcopy

import pytest

from src.services.drawing_correspondence import resolve_drawing_correspondence
from src.services.import_harness_contract import HarnessContractError, Limits

A, B = "a" * 64, "b" * 64


def fact(value=None, *, refs=None, state=None, alternatives=None):
    state = state or ("unknown" if value is None else "observed")
    return {"state": state, "value": value, "evidence_ids": list(refs or []),
            "alternatives": deepcopy(alternatives or [])}


def fixture():
    """Valid independent F2 schedule/plan request, all identities synthetic."""
    docs = [
        {"document_id": "schedule", "source_sha256": A, "page_count": 2,
         "revision_id": "design-release-1", "scope_id": "building-A"},
        {"document_id": "plan", "source_sha256": B, "page_count": 2,
         "revision_id": "design-release-1", "scope_id": "building-A"},
    ]
    evidence = [
        {"id": "ev-type", "document_id": "schedule", "source_sha256": A, "page": 1,
         "region": [0.1, 0.1, 0.9, 0.9],
         "text_quote": "F2 1F design-release-1 building-A 800 x 1600 mm local-width local-depth"},
        {"id": "ev-instance", "document_id": "plan", "source_sha256": B, "page": 2,
         "region": [0.1, 0.1, 0.9, 0.9],
         "text_quote": "F2 1F design-release-1 building-A X1/Y1 90 degrees"},
    ]
    tf = lambda value=None, **kw: fact(value, refs=["ev-type"], **kw)
    pf = lambda value=None, **kw: fact(value, refs=["ev-instance"], **kw)
    typ = {
        "id": "type-observation-1", "entity_id": "type-F2",
        "source": {"document_id": "schedule", "source_sha256": A, "page": 1},
        "mark": tf("F2"), "floor": tf("1F"), "revision": tf("design-release-1"),
        "scope": tf("building-A"), "evidence_ids": ["ev-type"], "member_kind": "foundation",
        "cross_section": {"width_mm": tf(800), "depth_mm": tf(1600),
                          "thickness_mm": tf(450), "diameter_mm": tf(state="not_applicable")},
        "section_axes": {"width_axis": tf("local-width"), "depth_axis": tf("local-depth")},
    }
    instance = {
        "id": "instance-observation-1", "entity_id": "foundation-at-X1-Y1",
        "source": {"document_id": "plan", "source_sha256": B, "page": 2},
        "mark": pf("F2"), "floor": pf("1F"), "revision": pf("design-release-1"),
        "scope": pf("building-A"), "evidence_ids": ["ev-instance"],
        "orientation_degrees": pf(90), "grid_reference": pf("X1/Y1"),
        "candidate_type_observation_ids": ["type-observation-1"],
    }
    return {"member_types": [typ], "instances": [instance],
            "source_manifest": docs, "trusted_evidence": evidence}


def resolve(request):
    return resolve_drawing_correspondence(**request)


def first(request):
    return resolve(request)["candidates"][0]


def test_separate_document_match_is_unconfirmed_proposal():
    request = fixture()
    result = resolve(request)
    row = result["candidates"][0]
    assert result["authority"] == "proposal_only"
    assert result["requires_review"] is row["requires_review"] is True
    assert result["geometry_status"] == row["geometry_status"] == "unavailable"
    assert row["status"] == "proposed"
    assert row["member_type_observation_id"] == "type-observation-1"
    assert row["member_type_id"] == "type-F2"
    assert row["instance_id"] == "foundation-at-X1-Y1"
    assert row["confirmation"] == result["confirmation"] == "unconfirmed"
    assert "human_review_required" in row["review_reasons"]


def test_all_originals_detached_and_deterministic_without_mutation():
    request = fixture()
    before = deepcopy(request)
    result = resolve(request)
    assert request == before
    assert result == resolve(request)
    for key, value in before.items():
        assert result[key] == value
    result["member_types"][0]["mark"]["value"] = "mutated"
    assert request == before


@pytest.mark.parametrize("mark", ["F2A", "F20", "F2 ", "f2", "Ｆ２"])
def test_symbols_not_prefix_normalized_or_fuzzily_matched(mark):
    request = fixture()
    request["member_types"][0]["mark"]["value"] = mark
    row = first(request)
    assert row["status"] == "unmatched"
    assert row["member_type_observation_id"] is None
    assert row["candidates"][0]["reasons"] == ["mark_mismatch"]


@pytest.mark.parametrize("role", ["member_types", "instances"])
@pytest.mark.parametrize("field", ["floor", "revision", "scope", "mark"])
@pytest.mark.parametrize("state", ["unknown", "not_applicable"])
def test_missing_context_never_wildcard(role, field, state):
    request = fixture()
    value = request[role][0][field]
    value.update(value=None, state=state)
    row = first(request)
    assert row["status"] != "proposed"
    assert row["member_type_observation_id"] is None


@pytest.mark.parametrize("field", ["floor", "revision", "scope"])
def test_known_context_mismatch_retained(field):
    request = fixture()
    request["member_types"][0][field]["value"] = "other"
    row = first(request)
    assert row["status"] == "unmatched"
    assert field + "_mismatch" in row["candidates"][0]["reasons"]


@pytest.mark.parametrize("field", ["revision_id", "scope_id"])
@pytest.mark.parametrize("value", [None, "different"])
def test_manifest_context_unknown_or_mismatch_blocks(field, value):
    request = fixture()
    request["source_manifest"][0][field] = value
    assert first(request)["status"] == "unresolved"


def test_rotated_f2_does_not_swap_cross_section_or_supply_world_axes():
    request = fixture()
    result = resolve(request)
    assert result["member_types"][0]["cross_section"]["width_mm"]["value"] == 800
    assert result["member_types"][0]["cross_section"]["depth_mm"]["value"] == 1600
    assert result["instances"][0]["orientation_degrees"]["value"] == 90
    assert "cross_section" not in result["candidates"][0]
    assert result["member_types"][0]["section_axes"] == request["member_types"][0]["section_axes"]


def test_unknown_orientation_and_axes_remain_review_not_derived():
    request = fixture()
    request["instances"][0]["orientation_degrees"].update(state="unknown", value=None)
    request["member_types"][0]["section_axes"]["width_axis"].update(state="unknown", value=None)
    row = first(request)
    assert row["status"] == "proposed"
    assert "instance.orientation_degrees_unknown" in row["review_reasons"]
    assert "type.type-observation-1.section_axes.width_axis_unknown" in row["review_reasons"]


def test_equal_dimensions_distinct_observations_not_merged():
    request = fixture()
    other = deepcopy(request["member_types"][0])
    other.update(id="type-observation-2", entity_id="type-F2-other")
    request["member_types"].append(other)
    row = first(request)
    assert row["status"] == "ambiguous"
    assert row["member_type_id"] is None
    assert len(row["candidates"]) == 2


@pytest.mark.parametrize("role", ["member_types", "instances"])
def test_duplicate_entity_readings_retained_without_selection(role):
    request = fixture()
    other = deepcopy(request[role][0])
    other["id"] += "-tile-2"
    request[role].append(other)
    result = resolve(request)
    assert len(result[role]) == 2
    assert result["duplicate_observations"][0]["observation_ids"] == sorted(
        row["id"] for row in request[role])
    assert all(row["member_type_observation_id"] is None for row in result["candidates"])
    assert all(row["status"] == "unresolved" for row in result["candidates"])


def test_unknown_competitor_prevents_false_unique_selection():
    request = fixture()
    other = deepcopy(request["member_types"][0])
    other.update(id="type-observation-2", entity_id="type-F2-other")
    other["scope"].update(state="unknown", value=None)
    request["member_types"].append(other)
    row = first(request)
    assert row["status"] == "unresolved"
    assert len(row["candidates"]) == 2
    assert row["member_type_observation_id"] is None


def test_explicit_dangling_candidate_and_duplicate_refs_not_discarded():
    request = fixture()
    refs = request["instances"][0]["candidate_type_observation_ids"]
    refs.extend(["missing", "missing"])
    row = first(request)
    assert row["candidate_type_observation_ids"] == refs
    assert row["status"] == "unresolved"
    assert "duplicate_candidate_references" in row["unresolved_reasons"]
    assert any("unknown_type_reference" in c["reasons"] for c in row["candidates"])


def test_conflict_alternatives_and_evidence_survive():
    request = fixture()
    row = request["instances"][0]
    row["mark"] = fact(state="conflict", refs=["ev-instance"], alternatives=[
        {"value": "F2", "evidence_ids": ["ev-instance"]},
        {"value": "F2A", "evidence_ids": ["ev-instance"]},
    ])
    result = resolve(request)
    assert result["instances"][0]["mark"] == row["mark"]
    assert result["candidates"][0]["status"] == "unresolved"


@pytest.mark.parametrize("role", ["member_types", "instances"])
def test_unknown_entity_id_not_claimed_as_membership(role):
    request = fixture()
    request[role][0]["entity_id"] = None
    assert first(request)["status"] == "unresolved"


@pytest.mark.parametrize("field,value,error", [
    ("page", 0, "invalid_source_page"),
    ("page", True, "invalid_source_page"),
    ("page", 3, "invalid_source_page"),
    ("source_sha256", "c" * 64, "source_not_in_manifest"),
    ("document_id", "unknown-doc", "source_not_in_manifest"),
])
def test_source_identity_is_bound(field, value, error):
    request = fixture()
    request["instances"][0]["source"][field] = value
    with pytest.raises(HarnessContractError, match=error):
        resolve(request)


def test_evidence_from_other_document_cannot_launder_context():
    request = fixture()
    instance = request["instances"][0]
    instance["evidence_ids"].append("ev-type")
    instance["scope"]["evidence_ids"] = ["ev-type"]
    with pytest.raises(HarnessContractError, match="observation_evidence_source_mismatch"):
        resolve(request)


@pytest.mark.parametrize("bad", [True, float("nan"), float("inf"), "90"])
def test_orientation_requires_finite_numeric_observation(bad):
    request = fixture()
    request["instances"][0]["orientation_degrees"]["value"] = bad
    with pytest.raises(HarnessContractError):
        resolve(request)


@pytest.mark.parametrize("role", ["member_types", "instances"])
@pytest.mark.parametrize("key", ["approved", "quantity", "confirmed", "world_width_mm"])
def test_extra_authority_or_dimensions_rejected(role, key):
    request = fixture()
    request[role][0][key] = True
    with pytest.raises(HarnessContractError, match="invalid_correspondence_keys"):
        resolve(request)


def test_empty_and_unreferenced_observations_remain_visible():
    request = fixture()
    request["instances"] = []
    result = resolve(request)
    assert result["candidates"] == []
    assert result["unreferenced_type_observation_ids"] == ["type-observation-1"]
    assert result["member_types"] == request["member_types"]


def test_limits_apply_before_work_and_to_full_output():
    with pytest.raises(HarnessContractError, match="byte_limit"):
        resolve_drawing_correspondence(**fixture(), limits=Limits(max_input_bytes=50))
    with pytest.raises(HarnessContractError, match="byte_limit"):
        resolve_drawing_correspondence(**fixture(), limits=Limits(max_output_bytes=50))
