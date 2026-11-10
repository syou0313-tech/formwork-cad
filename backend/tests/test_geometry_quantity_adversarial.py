"""Independent phase5 synthetic cases; no product formulas are used as oracles.

These cases prove conservative preview boundaries, not original drawing accuracy,
human approval, complete project quantities, or the correctness of connected A/B.
"""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP

import pytest

from src.services.import_harness_contract import HarnessContractError, canonical_digest
from src.services import geometry_quantity_bridge as bridge


SHA = "4" * 64
KIND = {"COL": "column", "GIR": "beam", "BEM": "beam", "FGB": "beam",
        "WAL": "wall", "FND": "foundation", "SLB": "slab", "SLA": "slab"}


def _observed(value=None, *, state=None):
    return {"state": state or ("unknown" if value is None else "observed"),
            "value": value, "evidence_ids": ["evidence-source"], "alternatives": []}


def _verified(value=None, *, state="verified"):
    return {"state": state, "value": value, "evidence_ids": ["evidence-geometry"],
            "alternatives": [], "validation_id": "independent-attestation" if state == "verified" else None}


def _case(*specs):
    """All facts are synthetic and explicit; no model/default values are trusted."""
    if not specs:
        specs = ({},)
    source = {"document_id": "synthetic-sheet", "source_sha256": SHA, "page": 1}
    evidence = {"id": "evidence-source", **source, "region": [0.1, 0.1, 0.9, 0.9],
                "text_quote": "Synthetic independently checked dimensions and context."}
    request = {
        "source_manifest": [{"document_id": "synthetic-sheet", "source_sha256": SHA,
                             "page_count": 1, "revision_id": "release-1", "scope_id": "whole-building"}],
        "trusted_evidence": [evidence], "member_types": [], "instances": [],
    }
    geometry = {
        "schema_version": "validated-box-input-v1", "correspondence_digest": "",
        "trusted_evidence": [{**evidence, "id": "evidence-geometry"}],
        "inventory": {"state": "verified_complete", "scope": "all_potential_contacts_across_floors",
                      "instance_observation_ids": [], "evidence_ids": ["evidence-geometry"],
                      "validation_id": "independent-inventory-check"},
        "members": [],
    }
    for index, specification in enumerate(specs):
        spec = {"kind": "COL", "w": .4, "d": .5, "h": 3.0, "x": index * 10.,
                "y": 0., "z": 1.5, "floor": "1F", "elevation": 0., **specification}
        kind = spec["kind"]
        identity, mark = "instance-" + str(index), "M" + str(index)
        context = {"mark": _observed(mark), "floor": _observed(spec["floor"]),
                   "revision": _observed("release-1"), "scope": _observed("whole-building")}
        request["member_types"].append({
            "id": "type-" + str(index), "entity_id": "type-entity-" + str(index),
            "source": deepcopy(source), **deepcopy(context), "evidence_ids": ["evidence-source"],
            "member_kind": KIND.get(kind, "other"),
            "cross_section": {"width_mm": _observed(spec["w"] * 1000),
                              "depth_mm": _observed(spec["d"] * 1000),
                              "thickness_mm": _observed(spec["h"] * 1000),
                              "diameter_mm": _observed(state="not_applicable")},
            "section_axes": {"width_axis": _observed("world-x"), "depth_axis": _observed("world-y")},
        })
        request["instances"].append({
            "id": identity, "entity_id": "physical-" + str(index), "source": deepcopy(source),
            **deepcopy(context), "evidence_ids": ["evidence-source"],
            "orientation_degrees": _observed(0), "grid_reference": _observed("X" + str(index) + "/Y0"),
            "candidate_type_observation_ids": ["type-" + str(index)],
        })
        geometry["inventory"]["instance_observation_ids"].append(identity)
        geometry["members"].append({
            "instance_observation_id": identity, "member_type": _verified(kind),
            "floor": _verified(spec["floor"]), "revision": _verified("release-1"),
            "scope": _verified("whole-building"),
            "section_bindings": _verified({"width_mm": "width_m", "depth_mm": "depth_m",
                                           "thickness_mm": "height_m", "diameter_mm": None}),
            "geometry": {
                "shape": _verified("axis_aligned_box"), "axis_basis": _verified("world_xy"),
                "dimension_basis": _verified("isolated_outer_dimensions"),
                "width_m": _verified(spec["w"]), "depth_m": _verified(spec["d"]),
                "height_m": _verified(spec["h"]), "center_x_m": _verified(spec["x"]),
                "center_y_m": _verified(spec["y"]), "center_z_m": _verified(spec["z"]),
                "floor_elevation_m": _verified(spec["elevation"]),
            },
            "context": {
                "connections": _verified("none"), "openings": _verified("none"),
                "slopes": _verified("none"), "haunches": _verified("none"), "special_faces": _verified("none"),
                "construction": _verified("ordinary_cast_in_place"),
                "bottom_policy": _verified(spec.get("bottom", "include" if kind in ("GIR", "BEM", "SLB", "SLA")
                                                        else "exclude" if kind == "FGB" else "not_applicable")),
            },
        })
    geometry["correspondence_digest"] = canonical_digest(request)
    return request, geometry


def _rebind(request, geometry):
    geometry["correspondence_digest"] = canonical_digest(request)


def _unknown(value):
    value.update(state="unknown", value=None, alternatives=[], validation_id=None)


def _half_up(value, places):
    """Independent decimal rounding of literal arithmetic, never a product helper."""
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _run(request, geometry):
    return bridge.propose_geometry_quantities(request, validated_geometry=geometry)


def _all_withheld(result):
    assert result["status"] == "unresolved"
    assert result["totals"] is None
    assert result["members"]
    assert all(row["quantities"] is None and row["status"] == "unresolved" for row in result["members"])


def test_no_geometry_never_turns_phase4_match_into_zero_or_complete():
    request, _ = _case()
    result = _run(request, None)
    _all_withheld(result)
    assert result["correspondence"]["candidates"][0]["status"] == "proposed"
    assert result["correspondence"]["geometry_status"] == "unavailable"
    assert result["members"][0]["validated_input"] is None


@pytest.mark.parametrize("spec,area,volume,bottom", [
    ({"kind": "COL", "w": .4, "d": .5, "h": 3}, 5.40, .600, 0),
    ({"kind": "FND", "w": 2, "d": 1.5, "h": .6}, 4.20, 1.800, 0),
    ({"kind": "GIR", "w": 4, "d": .3, "h": .6}, 6.36, .720, 1.2),
    ({"kind": "WAL", "w": 4, "d": .2, "h": 3}, 25.20, 2.400, 0),
    ({"kind": "FGB", "w": 4, "d": .3, "h": .6}, 5.16, .720, 0),
    ({"kind": "FGB", "w": 4, "d": .3, "h": .6, "bottom": "include"}, 6.36, .720, 1.2),
    ({"kind": "SLB", "w": 4, "d": 3, "h": .2}, 12.00, 2.400, 12),
    ({"kind": "SLB", "w": 4, "d": 3, "h": .2, "bottom": "exclude"}, 0.00, 2.400, 0),
])
def test_literal_independent_isolated_quantities(spec, area, volume, bottom):
    request, geometry = _case(spec)
    result = _run(request, geometry)
    row = result["members"][0]
    assert row["status"] == "ready_for_review", row["unresolved_reasons"]
    quantities = row["quantities"]
    assert quantities["formwork_area_m2"] == area
    assert quantities["concrete_volume_m3"] == volume
    assert quantities["bottom_reference"]["net_area_m2"] == pytest.approx(bottom)
    assert quantities["raw"]["deduction_m2"] == 0
    assert result["totals"] == {"formwork_area_m2": area, "concrete_volume_m3": volume}
    # Bottom reference is already part of the total, never an extra takeoff.
    assert quantities["formula"].startswith("EstimationService._calc_")
    for value in (result, row):
        assert value["authority"] == "proposal_only"
        assert value["confirmation"] == "unconfirmed"
        assert value["adoption_permitted"] is False
        assert value["requires_review"] is True


def test_half_up_member_rounding_precedes_total_and_bottom_stays_reference():
    spec = {"kind": "SLB", "w": 1.1, "d": 1.25, "h": .1}
    request, geometry = _case(spec, spec)
    result = _run(request, geometry)
    raw_area = Decimal("1.1") * Decimal("1.25")  # 1.375
    raw_volume = raw_area * Decimal(".1")  # .1375
    expected_area, expected_volume = _half_up(raw_area, 2), _half_up(raw_volume, 3)
    assert expected_area == Decimal("1.38") and expected_volume == Decimal(".138")
    for row in result["members"]:
        q = row["quantities"]
        assert q is not None, row["unresolved_reasons"]
        assert Decimal(str(q["formwork_area_m2"])) == expected_area
        assert Decimal(str(q["concrete_volume_m3"])) == expected_volume
        assert Decimal(str(q["bottom_reference"]["net_area_m2"])) == raw_area
    assert result["totals"] == {"formwork_area_m2": 2.76, "concrete_volume_m3": .276}
    assert expected_area * 2 != _half_up(raw_area * 2, 2)
    assert expected_volume * 2 != _half_up(raw_volume * 2, 3)


@pytest.mark.parametrize("field", ["width_m", "depth_m", "height_m", "center_x_m", "center_y_m",
                                  "center_z_m", "floor_elevation_m", "shape", "axis_basis", "dimension_basis"])
def test_unknown_geometry_never_defaulted(field):
    request, geometry = _case()
    _unknown(geometry["members"][0]["geometry"][field])
    result = _run(request, geometry)
    _all_withheld(result)
    assert result["validated_geometry"]["members"][0]["geometry"][field]["value"] is None


@pytest.mark.parametrize("field", ["connections", "openings", "construction", "bottom_policy", "slopes", "haunches", "special_faces"])
def test_unknown_context_never_defaulted(field):
    request, geometry = _case()
    _unknown(geometry["members"][0]["context"][field])
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("field", ["floor", "revision", "scope", "section_bindings", "member_type"])
def test_unknown_identity_or_binding_never_defaulted(field):
    request, geometry = _case()
    _unknown(geometry["members"][0][field])
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("state", ["unknown", "conflict"])
def test_incomplete_inventory_withholds_even_an_apparently_isolated_box(state):
    request, geometry = _case()
    geometry["inventory"].update(state=state, validation_id=None)
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("mutation", ["missing_member", "missing_inventory_member", "different_scope"])
def test_inventory_must_cover_every_potential_contact_across_floors(mutation):
    request, geometry = _case({}, {})
    if mutation == "missing_member":
        geometry["members"].pop()
    elif mutation == "missing_inventory_member":
        geometry["inventory"]["instance_observation_ids"].pop()
    else:
        geometry["inventory"]["scope"] = "current_floor_only"
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("spec", [
    {"x": 0, "y": 0, "z": 4.501},  # 1mm gap, conservatively unresolved
    {"x": 0, "y": 0, "z": 4.5},  # bottom-to-top touch
    {"x": .4, "y": 0},  # side contact
    {"x": 0, "y": 0},  # coincident full solids
    {"x": .4, "y": .5},  # corner only: unresolved, no contact-area claim
    {"x": 0, "y": 0, "floor": "2F", "elevation": 3, "z": -1.5},
])
def test_touch_overlap_and_cross_floor_contact_withhold_both_members(spec):
    request, geometry = _case({}, spec)
    result = _run(request, geometry)
    _all_withheld(result)
    assert all(any(x.startswith("potential_3d_contact_or_overlap:") for x in row["unresolved_reasons"])
               for row in result["members"])


def test_same_plan_footprint_with_proven_vertical_gap_is_not_contact():
    request, geometry = _case({}, {"x": 0, "y": 0, "z": 4.502})
    result = _run(request, geometry)
    assert result["status"] == "ready_for_review"
    assert result["totals"] == {"formwork_area_m2": 10.8, "concrete_volume_m3": 1.2}


@pytest.mark.parametrize("field,value", [
    ("shape", "rotated_box"), ("shape", None), ("axis_basis", "local_xy"),
    ("axis_basis", None), ("dimension_basis", "unknown_local_measurement"),
    ("dimension_basis", None), ("center_z_m", None), ("floor_elevation_m", None),
])
def test_unusable_spatial_frame_cannot_certify_other_member_isolation(field, value):
    request, geometry = _case({}, {"x": 100})
    fact = geometry["members"][1]["geometry"][field]
    if value is None:
        _unknown(fact)
    else:
        fact["value"] = value
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("field,value", [
    ("connections", "support_below"), ("connections", "side_contact"),
    ("openings", "present"), ("construction", "ground_supported"),
])
def test_support_and_contact_or_opening_hints_do_not_create_deductions(field, value):
    request, geometry = _case({"kind": "SLB", "w": 2, "d": 2, "h": .2})
    geometry["members"][0]["context"][field]["value"] = value
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("field,value", [("width_m", 0), ("width_m", -1), ("width_m", True),
                                        ("width_m", "0.4"), ("height_m", 1e100),
                                        ("center_x_m", float("nan")), ("center_z_m", float("inf"))])
def test_invalid_numeric_values_rejected_not_zero(field, value):
    request, geometry = _case()
    geometry["members"][0]["geometry"][field]["value"] = value
    with pytest.raises(HarnessContractError):
        _run(request, geometry)


@pytest.mark.parametrize("change", ["source_hash", "source_page", "missing_evidence", "validation_id", "legacy_observed", "schema", "duplicate_inventory"])
def test_provenance_and_validation_contract_fail_closed(change):
    request, geometry = _case()
    if change == "source_hash":
        geometry["trusted_evidence"][0]["source_sha256"] = "5" * 64
    elif change == "source_page":
        geometry["trusted_evidence"][0]["page"] = 2
    elif change == "missing_evidence":
        geometry["members"][0]["geometry"]["width_m"]["evidence_ids"] = ["unrelated"]
    elif change == "validation_id":
        geometry["members"][0]["geometry"]["width_m"]["validation_id"] = None
    elif change == "legacy_observed":
        geometry["members"][0]["geometry"]["width_m"]["state"] = "observed"
    elif change == "schema":
        geometry["schema_version"] = "future-version"
    else:
        geometry["inventory"]["instance_observation_ids"] *= 2
    with pytest.raises(HarnessContractError):
        _run(request, geometry)


def test_changed_source_fact_cannot_reuse_old_geometry_binding():
    request, geometry = _case()
    request["member_types"][0]["cross_section"]["width_mm"]["value"] = 600
    with pytest.raises(HarnessContractError, match="stale_correspondence_binding"):
        _run(request, geometry)
    _rebind(request, geometry)
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("change", ["null_binding", "source_unknown", "source_conflict", "unknown_axis", "unknown_orientation", "unresolved_floor"])
def test_source_uncertainty_not_overridden_by_geometry_assertions(change):
    request, geometry = _case()
    typ, instance = request["member_types"][0], request["instances"][0]
    if change == "null_binding":
        geometry["members"][0]["section_bindings"]["value"]["width_mm"] = None
    elif change == "source_unknown":
        typ["cross_section"]["width_mm"].update(state="unknown", value=None)
    elif change == "source_conflict":
        typ["cross_section"]["width_mm"].update(state="conflict", value=None, alternatives=[
            {"value": 400, "evidence_ids": ["evidence-source"]},
            {"value": 600, "evidence_ids": ["evidence-source"]}])
    elif change == "unknown_axis":
        typ["section_axes"]["width_axis"].update(state="unknown", value=None)
    elif change == "unknown_orientation":
        instance["orientation_degrees"].update(state="unknown", value=None)
    else:
        instance["floor"].update(state="unknown", value=None)
    _rebind(request, geometry)
    _all_withheld(_run(request, geometry))


def test_engine_dependency_change_withholds_without_rewriting_old_quantities(monkeypatch):
    request, geometry = _case()
    monkeypatch.setattr(bridge, "_engine_version_current", lambda: False)
    result = _run(request, geometry)
    _all_withheld(result)
    assert "reviewed_engine_source_version_unavailable_or_changed" in result["members"][0]["unresolved_reasons"]


def test_calculation_output_validation_failure_never_leaves_a_ready_value(monkeypatch):
    request, geometry = _case()
    monkeypatch.setattr(bridge, "_calculate", lambda *args: {"formwork_area_m2": float("nan"), "concrete_volume_m3": 0})
    _all_withheld(_run(request, geometry))


def test_source_rule_and_input_bindings_are_detached_reproducible_review_only():
    request, geometry = _case()
    old_request, old_geometry = deepcopy(request), deepcopy(geometry)
    result = _run(request, geometry)
    assert request == old_request and geometry == old_geometry
    assert result == _run(request, geometry)
    assert result["correspondence_digest"] == canonical_digest(request)
    assert result["input_digest"] == result["members"][0]["input_digest"]
    assert result["rule_version"] == result["members"][0]["rule_version"]
    assert all(len(x["sha256"]) == 64 for x in result["engine_sources"] + result["rule_documents"])
    assert result["members"][0]["source_documents"] == request["source_manifest"]
    result["validated_geometry"]["members"][0]["geometry"]["width_m"]["value"] = 999
    result["members"][0]["validated_input"]["geometry"]["width_m"]["value"] = 888
    assert request == old_request and geometry == old_geometry


def test_empty_request_is_not_complete_zero_project():
    request, geometry = _case()
    request.update(member_types=[], instances=[])
    geometry["members"] = []
    geometry["inventory"]["instance_observation_ids"] = []
    _rebind(request, geometry)
    result = _run(request, geometry)
    assert result["members"] == []
    assert result["totals"] is None
    assert result["status"] == "unresolved"


@pytest.mark.parametrize("field", ["slopes", "haunches"])
def test_unknown_shape_modification_cannot_certify_neighbor_isolation(field):
    request, geometry = _case({}, {"x": 100})
    _unknown(geometry["members"][1]["context"][field])
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("part", ["facts", "inventory"])
def test_same_document_id_different_revision_never_rebinds_geometry_evidence(part):
    request, geometry = _case()
    old = deepcopy(request["source_manifest"][0])
    old.update(source_sha256="5" * 64, revision_id="release-0")
    # Both source snapshots are legitimate registry entries. An ID-only map
    # incorrectly checks old evidence against the final current-snapshot row.
    request["source_manifest"].insert(0, old)
    old_evidence = {**geometry["trusted_evidence"][0], "id": "evidence-old",
                    "source_sha256": "5" * 64}
    geometry["trusted_evidence"].append(old_evidence)
    if part == "facts":
        geometry["members"][0]["geometry"]["width_m"]["evidence_ids"] = ["evidence-old"]
    else:
        geometry["inventory"]["evidence_ids"] = ["evidence-old"]
    _rebind(request, geometry)
    _all_withheld(_run(request, geometry))


def test_inventory_cannot_use_unrelated_scope_to_certify_no_unseen_contacts():
    request, geometry = _case()
    foreign = deepcopy(request["source_manifest"][0])
    foreign.update(document_id="other-building", source_sha256="6" * 64, scope_id="unrelated-building")
    request["source_manifest"].append(foreign)
    geometry["trusted_evidence"].append({**geometry["trusted_evidence"][0], "id": "evidence-foreign",
        "document_id": "other-building", "source_sha256": "6" * 64})
    geometry["inventory"]["evidence_ids"] = ["evidence-foreign"]
    _rebind(request, geometry)
    _all_withheld(_run(request, geometry))


def test_identical_source_section_axes_remain_contradictory_after_explicit_mapping():
    request, geometry = _case()
    request["member_types"][0]["section_axes"]["depth_axis"]["value"] = "world-x"
    _rebind(request, geometry)
    _all_withheld(_run(request, geometry))


def test_unbound_neighbor_source_dimension_cannot_certify_isolation():
    request, geometry = _case({}, {"x": 100})
    geometry["members"][1]["section_bindings"]["value"]["width_mm"] = None
    _all_withheld(_run(request, geometry))


@pytest.mark.parametrize("floor", [None, "different-floor"])
def test_unresolved_or_inconsistent_floor_cannot_certify_neighbor_isolation(floor):
    request, geometry = _case({}, {"x": 100})
    fact = geometry["members"][1]["floor"]
    if floor is None:
        _unknown(fact)
    else:
        fact["value"] = floor
    _all_withheld(_run(request, geometry))


def test_large_valid_box_float_halfway_volume_is_exact_or_withheld():
    # Exact rational values, not generated with product code: 37.995*99*2.5
    # = 9403.7625. HALF_UP is 9403.763, never 9403.762. Large dimensions
    # are within the declared input bound and must not hide float loss.
    request, geometry = _case({"kind": "SLB", "w": 37.995, "d": 99., "h": 2.5})
    result = _run(request, geometry)
    row = result["members"][0]
    if row["quantities"] is None:
        _all_withheld(result)
        assert row["unresolved_reasons"]
    else:
        expected = (Decimal("37.995") * Decimal("99") * Decimal("2.5")).quantize(
            Decimal(".001"), rounding=ROUND_HALF_UP)
        assert expected == Decimal("9403.763")
        assert Decimal(str(row["quantities"]["concrete_volume_m3"])) == expected


@pytest.mark.parametrize("version_part", ["rule", "engine", "rule_document"])
def test_calculation_identity_binds_rule_and_reviewed_code_snapshots(monkeypatch, version_part):
    request, geometry = _case()
    first = _run(request, geometry)
    if version_part == "rule":
        monkeypatch.setattr(bridge, "RULE_VERSION", "different-rule-snapshot")
    elif version_part == "engine":
        changed = {**bridge._CODE, "services/formwork_result.py": "9" * 64}
        monkeypatch.setattr(bridge, "_CODE", changed)
        monkeypatch.setattr(bridge, "_engine_version_current", lambda: True)
    else:
        changed = deepcopy(bridge.RULE_DOCUMENTS)
        changed[0]["sha256"] = "9" * 64
        monkeypatch.setattr(bridge, "RULE_DOCUMENTS", changed)
    second = _run(request, geometry)
    assert first["correspondence_digest"] == second["correspondence_digest"]
    assert first["input_digest"] != second["input_digest"]


@pytest.mark.parametrize("kind,bottom", [("COL", "not_applicable"), ("FND", "not_applicable"),
                                         ("WAL", "not_applicable"), ("GIR", "include"),
                                         ("BEM", "include"), ("FGB", "include"), ("FGB", "exclude")])
def test_float_rounding_mismatch_never_silently_accepted_for_other_supported_types(kind, bottom):
    request, geometry = _case({"kind": kind, "w": 37.995, "d": 99., "h": 2.5, "bottom": bottom})
    result = _run(request, geometry)
    row = result["members"][0]
    if row["quantities"] is None:
        _all_withheld(result)
        assert "legacy_formula_decimal_rounding_mismatch" in row["unresolved_reasons"]
    else:
        assert Decimal(str(row["quantities"]["concrete_volume_m3"])) == Decimal("9403.763")


def _preview_service(request, before_change=None, after_change=None):
    from unittest.mock import AsyncMock
    from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
    from src.services.geometry_quantity_preview import GeometryQuantityPreviewService
    from src.services.import_harness_contract import Limits
    payload = bridge.resolve_drawing_correspondence(**request)
    view = {"session_id": "synthetic-session", "version": 1, "generation": 1,
            "status": "PENDING", "checkpoint_status": "UNCONFIRMED",
            "paused": False, "cancelled": False, "snapshot_valid": True,
            "source_check": "verified_current_operation", "payload": payload,
            "request_digest": canonical_digest(request)}
    before, after = deepcopy(view), deepcopy(view)
    if before_change:
        before_change(before)
    if after_change:
        after_change(after)
    guarded = object.__new__(DrawingCorrespondenceHarnessService)
    guarded.limits = Limits()
    guarded.inspect = AsyncMock(side_effect=[before, after])
    return GeometryQuantityPreviewService(guarded), guarded


def _preview(service, geometry):
    import asyncio
    return asyncio.run(service.preview(session_id="synthetic-session", organization_id="synthetic-org",
        actor_id="synthetic-actor", expected_version=1, validated_geometry=geometry))


def test_preview_wrapper_checks_same_authorized_context_before_and_after():
    request, geometry = _case()
    service, guarded = _preview_service(request)
    result = _preview(service, geometry)
    assert result["status"] == "ready_for_review"
    assert result["adoption_permitted"] is False
    assert result["source_check"] == "verified_before_and_after_preview"
    assert guarded.inspect.await_count == 2
    assert guarded.inspect.await_args_list[0] == guarded.inspect.await_args_list[1]
    assert guarded.inspect.await_args.kwargs == {"session_id": "synthetic-session",
        "organization_id": "synthetic-org", "actor_id": "synthetic-actor"}


@pytest.mark.parametrize("change", [
    lambda v: v.update(snapshot_valid=False, payload=None),
    lambda v: v.update(paused=True),
    lambda v: v.update(cancelled=True),
    lambda v: v.update(checkpoint_status="INVALIDATED"),
    lambda v: v.update(source_check="not_checked"),
])
def test_preview_wrapper_never_calculates_from_an_unusable_checkpoint(change):
    request, geometry = _case()
    service, guarded = _preview_service(request, before_change=change)
    result = _preview(service, geometry)
    assert result["status"] == "unresolved" and result["preview"] is None
    assert guarded.inspect.await_count == 1


@pytest.mark.parametrize("change", [
    lambda v: v.update(version=2), lambda v: v.update(generation=2),
    lambda v: v.update(paused=True), lambda v: v.update(snapshot_valid=False, payload=None),
    lambda v: v["payload"]["candidates"][0].update(confirmation="approved"),
])
def test_preview_wrapper_withholds_if_checkpoint_changes_during_work(change):
    request, geometry = _case()
    service, guarded = _preview_service(request, after_change=change)
    result = _preview(service, geometry)
    assert result["status"] == "unresolved" and result["preview"] is None
    assert result["unresolved_reasons"] == ["correspondence_changed_during_quantity_preview"]
    assert guarded.inspect.await_count == 2


def test_preview_wrapper_keeps_no_geometry_preview_unavailable():
    request, _ = _case()
    service, guarded = _preview_service(request)
    result = _preview(service, None)
    assert result["status"] == "unresolved"
    _all_withheld(result["preview"])
    assert guarded.inspect.await_count == 2
