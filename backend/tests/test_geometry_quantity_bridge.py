"""Focused bounded bridge tests, using hand-derived isolated box expectations."""
from copy import deepcopy
from decimal import Decimal

import pytest

from src.services import geometry_quantity_bridge as bridge
from src.services.import_harness_contract import HarnessContractError, Limits


def _observed(value=None, state=None):
    return {"state": state or ("observed" if value is not None else "not_applicable"),
            "value": value, "evidence_ids": ["source"], "alternatives": []}


def _verified(value):
    return {"state": "verified", "value": value, "evidence_ids": ["geometry"],
            "alternatives": [], "validation_id": "independent-check"}


def fixture(kind="FND", dimensions=(0.8, 1.6, 0.45), bottom="not_applicable"):
    w, d, h = dimensions
    source = {"document_id": "sheet", "source_sha256": "a"*64, "page": 1}
    evidence = {"id": "source", **source, "region": [0.1, 0.1, 0.9, 0.9],
                "text_quote": "Synthetic source for an independently checked isolated box."}
    context = {"mark": _observed("M1"), "floor": _observed("1F"),
               "revision": _observed("release-1"), "scope": _observed("building-A")}
    request = {
        "source_manifest": [{"document_id": "sheet", "source_sha256": "a"*64,
                             "page_count": 1, "revision_id": "release-1", "scope_id": "building-A"}],
        "trusted_evidence": [evidence],
        "member_types": [{
            "id": "type-reading", "entity_id": "type-M1", "source": source,
            **deepcopy(context), "evidence_ids": ["source"],
            "member_kind": {"FND": "foundation", "COL": "column", "WAL": "wall",
                            "SLB": "slab", "FGB": "beam", "GIR": "beam", "BEM": "beam"}[kind],
            "cross_section": {"width_mm": _observed(float(Decimal(str(w))*1000)),
                              "depth_mm": _observed(float(Decimal(str(d))*1000)),
                              "thickness_mm": _observed(float(Decimal(str(h))*1000)),
                              "diameter_mm": _observed()},
            "section_axes": {"width_axis": _observed("world-x"), "depth_axis": _observed("world-y")},
        }],
        "instances": [{
            "id": "instance-reading", "entity_id": "physical-1", "source": source,
            **deepcopy(context), "evidence_ids": ["source"], "orientation_degrees": _observed(0),
            "grid_reference": _observed("X1/Y1"), "candidate_type_observation_ids": ["type-reading"],
        }],
    }
    geometry = {
        "schema_version": bridge.INPUT_VERSION, "correspondence_digest": bridge.geometry_input_digest(request),
        "trusted_evidence": [{**evidence, "id": "geometry"}],
        "inventory": {"state": "verified_complete", "scope": "all_potential_contacts_across_floors",
                      "instance_observation_ids": ["instance-reading"], "evidence_ids": ["geometry"],
                      "validation_id": "independent-inventory-check"},
        "members": [{
            "instance_observation_id": "instance-reading", "member_type": _verified(kind),
            "floor": _verified("1F"), "revision": _verified("release-1"), "scope": _verified("building-A"),
            "section_bindings": _verified({"width_mm": "width_m", "depth_mm": "depth_m",
                                           "thickness_mm": "height_m", "diameter_mm": None}),
            "geometry": {key: _verified(value) for key, value in {
                "shape": "axis_aligned_box", "axis_basis": "world_xy",
                "dimension_basis": "isolated_outer_dimensions",
                "width_m": w, "depth_m": d, "height_m": h, "center_x_m": 0,
                "center_y_m": 0, "center_z_m": 2, "floor_elevation_m": 0}.items()},
            "context": {key: _verified(value) for key, value in {
                "connections": "none", "openings": "none", "construction": "ordinary_cast_in_place",
                "bottom_policy": bottom, "slopes": "none", "haunches": "none", "special_faces": "none"}.items()},
        }],
    }
    return request, geometry


def propose(request, geometry):
    return bridge.propose_geometry_quantities(request, validated_geometry=geometry)


@pytest.mark.parametrize("kind,dims,bottom,area,volume,base", [
    ("COL", (.4, .5, 3), "not_applicable", 5.40, .600, 0),
    ("FND", (2, 1.5, .6), "not_applicable", 4.20, 1.800, 0),
    ("SLB", (4, 3, .2), "include", 12.00, 2.400, 12),
    ("SLB", (4, 3, .2), "exclude", 0, 2.400, 0),
    ("GIR", (4, .3, .6), "include", 6.36, .720, 1.2),
    ("BEM", (.3, 4, .6), "include", 6.36, .720, 1.2),
    ("WAL", (4, .2, 3), "not_applicable", 25.20, 2.400, 0),
    ("FGB", (4, .3, .6), "exclude", 5.16, .720, 0),
    ("FGB", (4, .3, .6), "include", 6.36, .720, 1.2),
    ("SLB", (1.005, 1, .1), "include", 1.01, .101, 1.005),
])
def test_hand_calculated_isolated_examples(kind, dims, bottom, area, volume, base):
    result = propose(*fixture(kind, dims, bottom))
    row = result["members"][0]
    assert row["status"] == "ready_for_review", row["unresolved_reasons"]
    quantity = row["quantities"]
    assert quantity["formwork_area_m2"] == area
    assert quantity["concrete_volume_m3"] == volume
    assert quantity["bottom_reference"]["net_area_m2"] == pytest.approx(base)
    assert quantity["raw"]["deduction_m2"] == 0
    assert result["totals"] == {"formwork_area_m2": area, "concrete_volume_m3": volume}
    assert quantity["formula"].startswith("EstimationService._calc_")
    assert quantity["engine_reasons"]
    assert row["rule_version"] and row["rule_documents"]
    assert result["adoption_permitted"] is row["adoption_permitted"] is False


def test_proposal_never_approves_correspondence_or_inputs():
    request, geometry = fixture()
    result = propose(request, geometry)
    assert result["authority"] == "proposal_only"
    assert result["confirmation"] == "unconfirmed"
    assert result["correspondence"]["geometry_status"] == "unavailable"
    assert result["correspondence"]["candidates"][0]["confirmation"] == "unconfirmed"
    assert result["requires_review"] is True
    assert result["members"][0]["validated_input"] == geometry["members"][0]


def test_no_geometry_does_not_promote_matching_type_to_geometry():
    result = bridge.propose_geometry_quantities(fixture()[0])
    assert result["status"] == "unresolved"
    assert result["members"][0]["quantities"] is None
    assert result["totals"] is None


def test_detached_and_deterministic_including_bottom_reference_timestamp():
    request, geometry = fixture("SLB", (4, 3, .2), "include")
    before = deepcopy((request, geometry))
    first, second = propose(request, geometry), propose(request, geometry)
    assert first == second
    assert (request, geometry) == before
    first["members"][0]["validated_input"]["geometry"]["width_m"]["value"] = 99
    assert (request, geometry) == before


@pytest.mark.parametrize("field", ["floor", "member_type", "revision", "scope", "section_bindings"])
def test_unknown_independent_fact_keeps_null(field):
    request, geometry = fixture()
    geometry["members"][0][field].update(state="unknown", value=None, validation_id=None)
    result = propose(request, geometry)
    assert result["members"][0]["quantities"] is None
    assert result["totals"] is None


@pytest.mark.parametrize("key", bridge.GEOMETRY_FIELDS)
def test_unknown_geometry_fact_keeps_null(key):
    request, geometry = fixture()
    geometry["members"][0]["geometry"][key].update(state="unknown", value=None, validation_id=None)
    assert propose(request, geometry)["members"][0]["quantities"] is None


@pytest.mark.parametrize("key", bridge.CONTEXT_FIELDS)
def test_unknown_construction_fact_keeps_null(key):
    request, geometry = fixture()
    geometry["members"][0]["context"][key].update(state="unknown", value=None, validation_id=None)
    assert propose(request, geometry)["members"][0]["quantities"] is None


@pytest.mark.parametrize("number", [True, "0.8", 0, -1, 1001, float("nan"), float("inf")])
def test_invalid_dimensions_fail_closed(number):
    request, geometry = fixture()
    geometry["members"][0]["geometry"]["width_m"]["value"] = number
    with pytest.raises(HarnessContractError):
        propose(request, geometry)


def test_precision_is_not_silently_rounded_into_supported_geometry():
    request, geometry = fixture()
    geometry["members"][0]["geometry"]["center_x_m"]["value"] = .0001
    row = propose(request, geometry)["members"][0]
    assert row["quantities"] is None
    assert "geometry_below_millimetre_precision:center_x_m" in row["unresolved_reasons"]


def test_existing_error_encoded_as_zero_never_escapes(monkeypatch):
    from src.services.estimation_service import EstimationService
    from src.services.formwork_result import FormworkResult
    monkeypatch.setattr(EstimationService, "_calc_foundation", lambda *args: FormworkResult(
        member_id="x", member_name="x", member_type="FND", gross_area=0,
        deduction=0, net_area=0, concrete_volume=0, reasons=["synthetic failure"], has_error=True))
    result = propose(*fixture())
    assert result["members"][0]["quantities"] is None
    assert result["totals"] is None
    assert "existing_engine_calculation_failed" in result["members"][0]["unresolved_reasons"]


def test_post_calculation_schema_failure_clears_quantity(monkeypatch):
    monkeypatch.setattr(bridge, "_calculate", lambda *args: {"bad": object()})
    result = propose(*fixture())
    assert result["members"][0]["status"] == "unresolved"
    assert result["members"][0]["quantities"] is None


def test_changed_existing_code_withholds_without_executing(monkeypatch):
    monkeypatch.setattr(bridge, "_engine_version_current", lambda: False)
    monkeypatch.setattr(bridge, "_calculate", lambda *args: pytest.fail("must not call old or changed formula"))
    row = propose(*fixture())["members"][0]
    assert row["quantities"] is None
    assert "reviewed_engine_source_version_unavailable_or_changed" in row["unresolved_reasons"]


def test_no_calculator_called_for_unknown_construction(monkeypatch):
    request, geometry = fixture()
    geometry["members"][0]["context"]["construction"].update(state="unknown", value=None, validation_id=None)
    monkeypatch.setattr(bridge, "_calculate", lambda *args: pytest.fail("unresolved input must not be calculated"))
    assert propose(request, geometry)["members"][0]["quantities"] is None


@pytest.mark.parametrize("change", [
    lambda r, g: g.update(correspondence_digest="0"*64),
    lambda r, g: g.update(schema_version="other"),
    lambda r, g: g["members"].append(deepcopy(g["members"][0])),
    lambda r, g: g["members"][0]["geometry"]["height_m"].update(validation_id=None),
    lambda r, g: g["members"][0]["geometry"]["height_m"].update(evidence_ids=[]),
    lambda r, g: g["trusted_evidence"][0].update(source_sha256="b"*64),
    lambda r, g: g["members"][0].update(approved=True),
    lambda r, g: g["members"][0]["section_bindings"]["value"].update(depth_mm="width_m"),
])
def test_structural_and_binding_tampering_rejected(change):
    request, geometry = fixture()
    change(request, geometry)
    with pytest.raises(HarnessContractError):
        propose(request, geometry)


def test_bounded_input_and_output():
    request, geometry = fixture()
    with pytest.raises(HarnessContractError):
        bridge.propose_geometry_quantities(request, validated_geometry=geometry,
                                            limits=Limits(max_input_bytes=10))
    with pytest.raises(HarnessContractError):
        bridge.propose_geometry_quantities(request, validated_geometry=geometry,
                                            limits=Limits(max_output_bytes=100))


def test_source_quantity_mismatch_is_not_overridden_by_verified_label():
    request, geometry = fixture()
    geometry["members"][0]["geometry"]["height_m"]["value"] = 1
    row = propose(request, geometry)["members"][0]
    assert row["quantities"] is None
    assert "source_section_thickness_mm_mismatch" in row["unresolved_reasons"]


def test_no_implicit_axis_swap_from_orientation():
    request, geometry = fixture()
    request["instances"][0]["orientation_degrees"]["value"] = 90
    geometry["correspondence_digest"] = bridge.geometry_input_digest(request)
    result = propose(request, geometry)
    # The original independent world dimensions are retained, not swapped.
    dims = result["members"][0]["validated_input"]["geometry"]
    assert dims["width_m"]["value"] == .8
    assert dims["depth_m"]["value"] == 1.6


@pytest.mark.parametrize("value", [None, {}, "not-a-list", 1, True])
def test_non_list_source_instances_have_stable_contract_error(value):
    request, _ = fixture()
    request["instances"] = value
    with pytest.raises(HarnessContractError, match="invalid_geometry_instances"):
        bridge.propose_geometry_quantities(request)

