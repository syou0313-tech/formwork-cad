"""Synthetic, pure bridge acceptance. No database, drawings, provider or IO."""
from copy import deepcopy

import pytest

from src.services.correspondence_observation_bridge import (
    assess_legacy_observations, legacy_observation_digest,
)
from src.services.import_harness_contract import HarnessContractError, Limits
from src.services.reading_contract import reading_observation
from test_drawing_correspondence import fixture, fact


def inputs():
    request = fixture()
    typ, instance = request["member_types"][0], request["instances"][0]
    typ["cross_section"]["thickness_mm"] = fact()
    typ["cross_section"]["diameter_mm"] = fact()
    typ["section_axes"]["width_axis"]["value"] = "local_width"
    typ["section_axes"]["depth_axis"]["value"] = "local_depth"
    instance["orientation_degrees"] = fact()
    raw = []
    mappings = []
    for index, (role, target) in enumerate((("member_types", typ), ("instances", instance))):
        readings = [
            {"field": key, "numeric_value": value, "boolean_value": None,
             "unit": "m", "axis": axis, "basis": "design",
             "source_text": str(value), "bbox_2d": [.1, .1, .2, .2],
             "source_scope": "current_view", "reference_text": None}
            for key, value, axis in (("width", .8, "local_width"), ("depth", 1.6, "local_depth"))
        ]
        source = target["source"]
        raw.append(reading_observation(
            {"name": "F2", "type": "FND", "width": .8, "depth": 1.6,
             "bbox_2d": [.1, .1, .3, .3], "grid_location": "X1/Y1",
             "input_evidence": {"field_readings": readings}},
            drawing_id=source["document_id"], page=source["page"],
            content_sha256=source["source_sha256"], source_format="pdf",
            extraction_mode="single",
        ))
        mappings.append({"input_index": index, "input_digest": legacy_observation_digest(raw[-1]),
                         "role": role, "observation": target})
    return {"observations": raw, "mappings": mappings,
            "source_manifest": request["source_manifest"],
            "trusted_evidence": request["trusted_evidence"]}


def refresh(data, index=0):
    data["mappings"][index]["input_digest"] = legacy_observation_digest(data["observations"][index])


def first(data):
    return assess_legacy_observations(**data)["assessments"][0]


def test_lossless_detached_deterministic_request_is_only_unconfirmed():
    data = inputs()
    before = deepcopy(data)
    result = assess_legacy_observations(**data)
    assert result["transform_ready"]
    assert result["original_inputs"] == data
    assert data == before
    assert result == assess_legacy_observations(**data)
    assert result["confirmation"] == "unconfirmed"
    assert result["authority"] == "proposal_only"
    assert result["geometry_status"] == "unavailable"
    assert result["requires_review"]
    assert len(result["correspondence_request"]["member_types"]) == 1
    result["original_inputs"]["observations"][0]["member"]["name"] = "mutated"
    assert data == before


def test_no_mapping_does_not_guess_identity_or_create_evidence():
    data = inputs()
    raw = data["observations"]
    result = assess_legacy_observations(raw)
    assert result["original_inputs"]["observations"] == raw
    assert result["original_inputs"]["trusted_evidence"] == []
    assert result["correspondence_request"] is None
    for row in result["assessments"]:
        assert {"entity_identity_unknown", "floor_unknown", "revision_unknown",
                "scope_unknown", "observation_identity_unknown"} <= set(row["unresolved_reasons"])


@pytest.mark.parametrize("key,value", [
    ("drawing_id", None), ("drawing_id", ""), ("content_sha256", None),
    ("content_sha256", "A" * 64), ("page", None), ("page", True), ("page", 0),
])
def test_mapping_cannot_fill_missing_or_invalid_original_source(key, value):
    data = inputs()
    data["observations"][0]["source"][key] = value
    refresh(data)
    result = assess_legacy_observations(**data)
    assert not result["transform_ready"]
    assert result["correspondence_request"] is None
    assert "legacy_mapping_source_mismatch" in result["assessments"][0]["unresolved_reasons"]


@pytest.mark.parametrize("field", ["floor", "revision", "scope"])
@pytest.mark.parametrize("state", ["unknown", "conflict", "not_applicable"])
def test_missing_context_or_conflict_is_never_wildcard(field, state):
    data = inputs()
    value = data["mappings"][0]["observation"][field]
    value.update(state=state, value=None, alternatives=[])
    if state == "conflict":
        value["alternatives"] = [{"value": name, "evidence_ids": value["evidence_ids"]}
                                 for name in ("one", "two")]
    assert field + "_" + state in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("field", ["revision_id", "scope_id"])
@pytest.mark.parametrize("value", [None, "another-release"])
def test_manifest_unknown_or_changed_context_stays_unresolved(field, value):
    data = inputs()
    data["source_manifest"][0][field] = value
    assert not first(data)["transform_ready"]


def test_missing_entity_is_unresolved_even_with_full_dimensions():
    data = inputs()
    data["mappings"][0]["observation"]["entity_id"] = None
    assert "entity_identity_unknown" in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("status", ["unknown", "unresolved", "ambiguous", "conflicting"])
def test_mapping_cannot_promote_unknown_or_conflicting_dimensions(status):
    data = inputs()
    data["observations"][0]["fields"]["width"]["status"] = status
    refresh(data)
    assert "legacy_dimension_projection_mismatch:width_mm" in first(data)["unresolved_reasons"]


def test_mapping_cannot_change_value_mark_axis_or_swap_rotated_dimensions():
    data = inputs()
    target = data["mappings"][0]["observation"]
    target["mark"]["value"] = "F2A"
    target["cross_section"]["width_mm"]["value"] = 1600
    target["section_axes"]["width_axis"]["value"] = "local_depth"
    reasons = first(data)["unresolved_reasons"]
    assert "legacy_mark_projection_mismatch" in reasons
    assert "legacy_dimension_projection_mismatch:width_mm" in reasons
    assert "legacy_axis_projection_mismatch:width_axis" in reasons


def test_height_is_not_invented_as_thickness_and_direction_not_angle():
    data = inputs()
    data["mappings"][0]["observation"]["cross_section"]["thickness_mm"] = fact(450, refs=["ev-type"])
    data["mappings"][1]["observation"]["orientation_degrees"] = fact(90, refs=["ev-instance"])
    result = assess_legacy_observations(**data)
    assert "legacy_section_semantics_unavailable:thickness_mm" in result["assessments"][0]["unresolved_reasons"]
    assert "legacy_orientation_unavailable" in result["assessments"][1]["unresolved_reasons"]


def test_stale_digest_and_source_rebinding_block_complete_request():
    data = inputs()
    data["observations"][0]["member"]["name"] = "F3"
    result = assess_legacy_observations(**data)
    assert "legacy_mapping_digest_mismatch" in result["assessments"][0]["unresolved_reasons"]
    assert result["correspondence_request"] is None
    assert result["assessments"][1]["transform_ready"]


def duplicate(data, *, same_identity=True, same_content=True):
    data["observations"].append(deepcopy(data["observations"][0]))
    data["mappings"].append(deepcopy(data["mappings"][0]))
    data["mappings"][-1]["input_index"] = 2
    if not same_identity:
        data["mappings"][-1]["observation"]["id"] = "another-observation"
        data["mappings"][-1]["observation"]["entity_id"] = "another-entity"
    if not same_content:
        data["observations"][-1]["extra_provenance"] = {"original_text": "other"}
        refresh(data, 2)


def test_exact_explicit_identity_retry_retains_both_original_occurrences():
    data = inputs()
    duplicate(data)
    result = assess_legacy_observations(**data)
    assert result["transform_ready"]
    assert len(result["original_inputs"]["observations"]) == 3
    assert len(result["assessments"]) == 3
    assert len(result["correspondence_request"]["member_types"]) == 1
    assert result["assessments"][2]["idempotent_of_input_index"] == 0


def test_equal_content_with_different_identities_is_never_deduplicated():
    data = inputs()
    duplicate(data, same_identity=False)
    result = assess_legacy_observations(**data)
    assert result["transform_ready"]
    assert len(result["correspondence_request"]["member_types"]) == 2
    assert all(row["idempotent_of_input_index"] is None for row in result["assessments"])


def test_duplicate_identity_with_changed_original_is_unresolved_not_dropped():
    data = inputs()
    duplicate(data, same_content=False)
    result = assess_legacy_observations(**data)
    assert result["correspondence_request"] is None
    for index in (0, 2):
        assert "observation_identity_content_conflict" in result["assessments"][index]["unresolved_reasons"]
    assert result["original_inputs"] == data


def test_no_id_mapping_keeps_identical_occurrences():
    raw = inputs()["observations"][0]
    result = assess_legacy_observations([raw, deepcopy(raw)])
    assert len(result["assessments"]) == 2
    assert not result["observation_groups"]
    assert result["correspondence_request"] is None


@pytest.mark.parametrize("box", [[.1, .1, .3, .3], [.3, .1, .5, .3]])
@pytest.mark.parametrize("tile_id", [0, "0", 1])
def test_tile_overlap_or_touch_preserved_without_proximity_dedup(box, tile_id):
    data = inputs()
    duplicate(data, same_identity=False)
    data["observations"][0]["source"]["tile_id"] = 0
    data["observations"][2]["source"]["tile_id"] = tile_id
    data["observations"][2]["source"]["bbox_2d"] = box
    refresh(data, 0)
    refresh(data, 2)
    result = assess_legacy_observations(**data)
    assert result["correspondence_request"] is None
    assert len(result["original_inputs"]["observations"]) == 3
    for index in (0, 2):
        assert "tile_physical_identity_unproven" in result["assessments"][index]["unresolved_reasons"]
    assert any(group["kind"] == "possible_tile_overlap" for group in result["observation_groups"])


def test_unknown_tile_space_never_claims_uniqueness():
    data = inputs()
    data["observations"][0]["source"].update(tile_id=0, bbox_space="tile")
    refresh(data)
    assert "tile_overlap_location_unknown" in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("changes", [{"mode": "tiled"}, {"bbox_origin": "tile_union"}])
def test_legacy_merged_tile_inventory_cannot_be_recreated(changes):
    data = inputs()
    data["observations"][0]["source"].update(changes)
    refresh(data)
    assert "legacy_tile_merge_inventory_unverified" in first(data)["unresolved_reasons"]


def test_raw_malformed_field_reading_and_all_provenance_remain():
    data = inputs()
    values = [None, "malformed", {"tile_sources": [{"tile_id": "0"}, {"tile_id": 0}],
                                "unsupported_future_field": {"all": [1, 2, 3]}}]
    data["observations"][0]["evidence"]["input_evidence"]["field_readings"] = values
    data["observations"][0]["field_evidence_issues"] = ["field_readings.malformed"]
    refresh(data)
    result = assess_legacy_observations(**data)
    assert result["original_inputs"] == data
    assert "legacy_field_evidence_unresolved" in result["assessments"][0]["unresolved_reasons"]
    assert len(result["assessments"][0]["tile_provenance_paths"]) == 3


@pytest.mark.parametrize("bad", [None, 0, [], "raw"])
def test_nonobject_original_preserved_and_unresolved(bad):
    result = assess_legacy_observations([bad])
    assert result["original_inputs"]["observations"] == [bad]
    assert "legacy_observation_not_object" in result["assessments"][0]["unresolved_reasons"]


def test_empty_input_is_not_complete():
    result = assess_legacy_observations([])
    assert not result["transform_ready"]
    assert result["unresolved_reasons"] == ["no_legacy_observations"]


@pytest.mark.parametrize("update,code", [
    ({"input_index": True}, "invalid_legacy_mapping_index"),
    ({"input_index": -1}, "invalid_legacy_mapping_index"),
    ({"role": "approved"}, "invalid_legacy_mapping_role"),
    ({"input_digest": "A" * 64}, "invalid_legacy_mapping_digest"),
    ({"extra": True}, "invalid_legacy_mapping"),
])
def test_invalid_mapping_rejected_not_silently_repaired(update, code):
    data = inputs()
    data["mappings"][0].update(update)
    with pytest.raises(HarnessContractError) as exc:
        assess_legacy_observations(**data)
    assert exc.value.code == code


def test_mapping_duplicate_ordinal_rejected():
    data = inputs()
    data["mappings"].append(deepcopy(data["mappings"][0]))
    with pytest.raises(HarnessContractError, match="duplicate_legacy_mapping_index"):
        assess_legacy_observations(**data)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), (1, 2), {1: "bad"}])
def test_unsafe_json_rejected_without_truncation(value):
    with pytest.raises(HarnessContractError):
        assess_legacy_observations([value])


@pytest.mark.parametrize("limits", [
    Limits(max_input_bytes=100), Limits(max_output_bytes=100),
    Limits(max_items=50), Limits(max_depth=3),
])
def test_bounded_inputs_and_outputs_fail_closed(limits):
    with pytest.raises(HarnessContractError):
        assess_legacy_observations(**inputs(), limits=limits)


def test_target_approval_field_is_not_accepted():
    data = inputs()
    data["mappings"][0]["observation"]["confirmation"] = "confirmed"
    with pytest.raises(HarnessContractError, match="invalid_correspondence_keys"):
        assess_legacy_observations(**data)


@pytest.mark.parametrize("mutation", [
    "missing", "conflict", "source", "referenced", "issues",
])
def test_mapping_cannot_replace_missing_conflicting_or_foreign_field_evidence(mutation):
    data = inputs()
    field = data["observations"][0]["fields"]["width"]
    if mutation == "missing":
        field["candidates"] = []
    elif mutation == "conflict":
        field["candidates"][0]["canonical_value"] = 1.6
    elif mutation == "source":
        field["candidates"][0]["source"]["drawing_id"] = "plan"
    elif mutation == "referenced":
        field["candidates"][0]["source_scope"] = "referenced_view"
    else:
        field["candidates"][0]["issues"] = ["bbox"]
    refresh(data)
    assert not first(data)["transform_ready"]


def test_three_exact_tile_observation_retries_do_not_become_physical_merges():
    data = inputs()
    data["observations"][0]["source"]["tile_id"] = 0
    refresh(data)
    duplicate(data)
    duplicate(data)
    data["mappings"][-1]["input_index"] = 3
    result = assess_legacy_observations(**data)
    assert result["transform_ready"]
    assert len(result["assessments"]) == 4
    assert len(result["correspondence_request"]["member_types"]) == 1
    assert all(group["kind"] != "possible_tile_overlap" for group in result["observation_groups"])


def test_uppercase_target_source_does_not_crash_or_hide_exact_source_mismatch():
    data = inputs()
    data["mappings"][0]["observation"]["source"]["source_sha256"] = "A" * 64
    assert "legacy_mapping_source_mismatch" in first(data)["unresolved_reasons"]


def test_legacy_evidence_alternatives_cannot_be_resolved_by_context_mapping():
    data = inputs()
    data["observations"][0]["evidence"]["_input_evidence_alternatives"] = [
        {"width": .8}, {"width": 1.6},
    ]
    refresh(data)
    assert "legacy_evidence_alternatives_unresolved" in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("kind", ["column", "beam", "wall", "slab", "other", "unknown"])
def test_legacy_foundation_cannot_be_retyped_by_context_mapping(kind):
    data = inputs()
    data["mappings"][0]["observation"]["member_kind"] = kind
    assert "legacy_member_kind_projection_mismatch" in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("kind", [None, "", "unknown", "FGB", "fnd", "ＦＮＤ", {}, 2])
def test_unknown_legacy_member_kind_remains_unresolved(kind):
    data = inputs()
    data["observations"][0]["member"]["type"] = kind
    refresh(data)
    assert "legacy_member_kind_unknown" in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("axis", ["local_depth", "X", "unknown", None])
def test_candidate_axis_cannot_disagree_with_field_axis(axis):
    data = inputs()
    data["observations"][0]["fields"]["width"]["candidates"][0]["axis"] = axis
    refresh(data)
    assert not first(data)["transform_ready"]
    assert "legacy_candidate_axis_mismatch:width" in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("update", [{"numeric_value": 1.6}, {"unit": "unknown"}, {"field": "depth"}])
def test_candidate_reported_value_unit_and_field_not_silently_reinterpreted(update):
    data = inputs()
    data["observations"][0]["fields"]["width"]["candidates"][0].update(update)
    refresh(data)
    assert not first(data)["transform_ready"]


def test_cross_role_match_cannot_discard_incompatible_legacy_instance_kind():
    data = inputs()
    data["observations"][0]["member"]["type"] = "COL"
    data["mappings"][0]["observation"]["member_kind"] = "column"
    refresh(data)
    result = assess_legacy_observations(**data)
    assert result["assessments"][0]["transform_ready"]
    assert not result["transform_ready"]
    assert "legacy_instance_type_kind_mismatch" in result["assessments"][1]["unresolved_reasons"]


def test_unknown_legacy_instance_kind_is_not_silently_lost():
    data = inputs()
    data["observations"][1]["member"]["type"] = None
    refresh(data, 1)
    result = assess_legacy_observations(**data)
    assert "legacy_member_kind_unknown" in result["assessments"][1]["unresolved_reasons"]


@pytest.mark.parametrize("field", ["width_mm", "depth_mm", "thickness_mm", "diameter_mm"])
def test_mapping_cannot_hide_missing_or_candidate_dimensions_as_not_applicable(field):
    data = inputs()
    data["mappings"][0]["observation"]["cross_section"][field] = fact(
        state="not_applicable", refs=["ev-type"])
    assert "legacy_dimension_state_projection_mismatch:" + field in first(data)["unresolved_reasons"]


@pytest.mark.parametrize("field", ["width_axis", "depth_axis"])
def test_mapping_cannot_invent_not_applicable_section_axes(field):
    data = inputs()
    data["mappings"][0]["observation"]["section_axes"][field] = fact(
        state="not_applicable", refs=["ev-type"])
    assert not first(data)["transform_ready"]


@pytest.mark.parametrize("field", ["orientation_degrees", "grid_reference"])
def test_mapping_cannot_hide_instance_uncertainty_as_not_applicable(field):
    data = inputs()
    data["mappings"][1]["observation"][field] = fact(
        state="not_applicable", refs=["ev-instance"])
    result = assess_legacy_observations(**data)
    assert not result["assessments"][1]["transform_ready"]
