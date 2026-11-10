"""Data-only contract and later-stage regression, independent of real DB/AI."""
import asyncio
from copy import deepcopy
import pytest
from src.services.offline_comparison_adapters import (
    METHODS, freeze_contract, validate_run_binding, replay_later_stages, replay_staged_later,
)
from src.services.import_harness_contract import HarnessContractError, canonical_digest
from src.services.offline_comparison import replay_stages
from test_geometry_quantity_bridge import fixture as geometry_fixture
from test_import_stage_adapter import fixtures
from test_offline_comparison import connected_fixture


def configurations():
    common = {"source_manifest": [{"document_id": "synthetic", "source_sha256": "a" * 64, "page_count": 1, "revision_id": "r1", "scope_id": "s1"}],
        "oracle_sha256": "b" * 64, "model": {"provider": "synthetic", "model_snapshot": "fixed", "parameters": {}},
        "budget": {"currency": "USD", "total_limit": "4", "per_attempt_limit": "1", "max_attempts": 4, "rate_sha256": "a" * 64}, "trials": {"repetitions": 1, "order": list(METHODS)},
        "review_protocol": {"protocol_sha256": "a" * 64, "blinded_order": True}, "calculation_rules_sha256": "c" * 64,
        "preprocessing_sha256": "d" * 64, "extraction_semantics_sha256": "e" * 64}
    return {method: {**deepcopy(common), "prompt_sha256": ("a" if index == 0 else "b") * 64,
                    "schema_sha256": "f" * 64, "pipeline": "bulk" if index < 2 else "staged",
                    "independent_check": index == 3} for index, method in enumerate(METHODS)}


def packet():
    request, geometry = geometry_fixture()
    return {"kind": "synthetic_fixture", "correspondence_request": request,
            "validated_geometry": geometry, "independent_review": None}


def test_contract_is_detached_and_reproducible():
    configs = configurations()
    before = deepcopy(configs)
    contract = freeze_contract(configs)
    for method in METHODS:
        assert validate_run_binding(contract, method, configs[method]) == contract["contract_digest"]
    assert configs == before
    configs["current_bulk"]["budget"]["total_limit"] = "100"
    assert contract["configurations"]["current_bulk"]["budget"]["total_limit"] == "4"


@pytest.mark.parametrize("key", ["source_manifest", "oracle_sha256", "model", "budget", "trials",
                                  "review_protocol", "calculation_rules_sha256", "preprocessing_sha256",
                                  "extraction_semantics_sha256"])
@pytest.mark.parametrize("method", METHODS[1:])
def test_changed_conditions_cannot_hide_in_improved_arm(key, method):
    configs = configurations()
    value = configs[method][key]
    if type(value) is dict:
        if key == "model": value["model_snapshot"] = "different"
        elif key == "budget": value["total_limit"] = "5"
        elif key == "trials": value["repetitions"] = 2
        else: value["protocol_sha256"] = "0" * 64
    elif type(value) is list: value[0]["source_sha256"] = "f" * 64
    else: configs[method][key] = "0" * 64
    with pytest.raises(ValueError, match="comparison_condition_mismatch"):
        freeze_contract(configs)


def test_identical_bulk_format_is_not_a_new_arm():
    configs = configurations()
    configs["prompt_schema_only"]["prompt_sha256"] = configs["current_bulk"]["prompt_sha256"]
    with pytest.raises(ValueError, match="format_delta_required"):
        freeze_contract(configs)


@pytest.mark.parametrize("change", ["contract", "configuration", "extra", "method"])
def test_changed_frozen_run_binding_is_rejected(change):
    configs = configurations(); contract = freeze_contract(configs)
    method = "staged"; config = deepcopy(configs[method])
    if change == "contract": contract["contract_digest"] = "0" * 64
    elif change == "configuration": config["model"]["model_snapshot"] = "different"
    elif change == "extra": contract["transport"] = "http"
    else: method = "other"
    with pytest.raises(ValueError): validate_run_binding(contract, method, config)


def test_quantity_computed_but_missing_independent_review_withholds_final():
    data = packet(); before = deepcopy(data)
    result = replay_later_stages(data)
    # Independently hand-derived isolated foundation: 2*(.8+1.6)*.45 and .8*1.6*.45.
    assert result["calculate"]["totals"] == {"formwork_area_m2": 2.16, "concrete_volume_m3": .576}
    assert result["faces"]["status"] == "supplied_geometry_only"
    assert result["final_quantity_preview"] is None
    assert result["verify"]["summary"]["comparison_status"] == "not_compared"
    assert result["real_metrics"] is None and result["real_method_status"] == "not_run"
    assert not result["adoption_permitted"] and not result["harness_stage_progress"]
    assert data == before


@pytest.mark.parametrize("change", ["missing", "construction", "contact", "inventory"])
def test_unknown_or_unsupported_geometry_stays_null(change):
    data = packet(); geometry = data["validated_geometry"]
    if change == "missing": data["validated_geometry"] = None
    elif change == "construction": geometry["members"][0]["context"]["construction"].update(state="unknown", value=None, validation_id=None)
    elif change == "contact": geometry["members"][0]["context"]["connections"]["value"] = "present"
    else: geometry["inventory"].update(state="unknown", validation_id=None)
    result = replay_later_stages(data)
    assert result["faces"]["status"] == "unresolved"
    assert result["calculate"]["totals"] is None
    assert result["final_quantity_preview"] is None


def test_stale_geometry_binding_rejected():
    data = packet(); data["validated_geometry"]["correspondence_digest"] = "0" * 64
    with pytest.raises(HarnessContractError): replay_later_stages(data)


@pytest.mark.parametrize("bad", [lambda: None, float("nan"), object()])
def test_non_data_payload_rejected_before_work(bad):
    data = packet(); data["validated_geometry"] = bad
    with pytest.raises(HarnessContractError): replay_later_stages(data)


def test_connected_pipeline_preserves_unprovided_geometry_hold():
    outputs, materials = fixtures()
    stages = asyncio.run(replay_stages(outputs, materials))
    catalog, review = connected_fixture(stages)
    result = asyncio.run(replay_staged_later(outputs, materials, catalog, independent_review=review))
    later = result["later_stages"]
    assert later["verify"]["summary"]["comparison_status"] == "matched"
    assert later["calculate"]["totals"] is None
    assert later["final_quantity_preview"] is None
    assert not later["independent_rereading_verified"]


def test_connected_pipeline_geometry_and_separate_assertions():
    outputs, materials = fixtures()
    stages = asyncio.run(replay_stages(outputs, materials))
    catalog, review = connected_fixture(stages)
    request = catalog["request"]
    _, geometry = geometry_fixture("FGB", (.8, 1.2, .45), "exclude")
    geometry["correspondence_digest"] = canonical_digest(request)
    geometry["trusted_evidence"][0].update(document_id="schedule", source_sha256="a"*64, page=1)
    geometry["inventory"]["instance_observation_ids"] = ["instance-observation-1"]
    row = geometry["members"][0]
    row["instance_observation_id"] = "instance-observation-1"
    row["revision"]["value"] = "design-release-1"
    row["section_bindings"]["value"]["thickness_mm"] = None
    result = asyncio.run(replay_staged_later(outputs, materials, catalog,
        validated_geometry=geometry, independent_review=review))
    later = result["later_stages"]
    assert later["verify"]["summary"]["comparison_status"] == "matched"
    assert later["calculate"]["totals"] == {"formwork_area_m2": 1.8, "concrete_volume_m3": .432}
    assert later["final_quantity_preview"]["totals"] == later["calculate"]["totals"]
    assert not later["adoption_permitted"]
    review["member_types"][0]["cross_section"]["width_mm"]["value"] = 801
    mismatch = asyncio.run(replay_staged_later(outputs, materials, catalog,
        validated_geometry=geometry, independent_review=review))["later_stages"]
    assert mismatch["final_quantity_preview"] is None
    assert mismatch["verify"]["summary"]["comparison_status"] == "issues"
    review["correspondence_digest"] = "0" * 64
    stale = asyncio.run(replay_staged_later(outputs, materials, catalog,
        validated_geometry=geometry, independent_review=review))["later_stages"]
    assert stale["verify"]["status"] == "stale"
    assert stale["final_quantity_preview"] is None


@pytest.mark.parametrize("key", ["prompt_sha256", "schema_sha256"])
def test_crosscheck_cannot_change_staged_extraction(key):
    configs = configurations()
    configs["staged_crosscheck_independent"][key] = "0" * 64
    with pytest.raises(ValueError, match="crosscheck_extraction_delta_forbidden"):
        freeze_contract(configs)


@pytest.mark.parametrize("key", ["model", "budget", "trials", "review_protocol"])
def test_nonempty_placeholder_is_not_a_valid_configuration(key):
    configs = configurations()
    for config in configs.values(): config[key] = {"x": 1}
    with pytest.raises(ValueError): freeze_contract(configs)
