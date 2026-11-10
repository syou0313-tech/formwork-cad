"""Independent synthetic-only replay safety regressions; no DB/network."""
import asyncio
from copy import deepcopy
import pytest
from src.services.offline_comparison import comparison_manifest, replay_stages, replay_review
from src.services.import_harness_contract import HarnessContractError
from test_import_stage_adapter import fixtures
from test_independent_reading_review import fixture

@pytest.mark.parametrize("stage", ["prepare", "schedule", "plan", "match"])
def test_nonfinite_material_never_executes(stage):
    outputs, materials = fixtures()
    materials[stage]["adversarial"] = float("nan")
    with pytest.raises(HarnessContractError):
        asyncio.run(replay_stages(outputs, materials))

@pytest.mark.parametrize("stage", ["prepare", "schedule", "plan"])
def test_empty_catalog_never_advances_to_success(stage):
    outputs, materials = fixtures()
    materials[stage]["observations"] = []
    result = asyncio.run(replay_stages(outputs, materials))
    assert result["records"][-1]["stage"] == stage
    assert result["records"][-1]["artifact"]["unresolved"]
    assert not result["adoption_permitted"]
    assert result["provider_calls"] == 0

@pytest.mark.parametrize("stage", ["schedule", "plan", "match"])
def test_changed_source_never_reuses_prior_stage(stage):
    outputs, materials = fixtures()
    materials[stage]["source_sha256"] = "b" * 64
    with pytest.raises(HarnessContractError):
        asyncio.run(replay_stages(outputs, materials))


def test_manifest_mutation_does_not_enable_later_calls():
    first = comparison_manifest()
    first["real_methods"]["current_bulk"].update(status="completed", metrics={"precision": 1})
    second = comparison_manifest()
    assert second["real_methods"]["current_bulk"]["status"] == "not_run"
    assert second["real_methods"]["current_bulk"]["metrics"] is None


def test_empty_review_cannot_prove_reading():
    request, packet = fixture()
    packet["member_types"] = []
    packet["instances"] = []
    result = replay_review(request, packet)
    assert not result["adoption_permitted"]
    assert not result["independent_rereading_verified"]
    assert result["summary"]["comparison_status"] != "matched"


@pytest.mark.parametrize("mutation", ["extra_type", "duplicate_instance_mapping", "missing_match", "unresolved_artifact"])
def test_explicit_bridge_cannot_hide_inventory_or_unresolved(mutation):
    from test_offline_comparison import connected_fixture
    from src.services.offline_comparison import bridge_explicit_synthetic_catalog
    from src.services.import_harness_contract import canonical_digest
    result = asyncio.run(replay_stages(*fixtures()))
    catalog, _ = connected_fixture(result)
    if mutation == "extra_type": catalog["member_types"].append(deepcopy(catalog["member_types"][0]))
    elif mutation == "duplicate_instance_mapping": catalog["instances"].append(deepcopy(catalog["instances"][0]))
    elif mutation == "missing_match": result["records"][3]["artifact"]["payload"]["candidates"] = []
    else: result["records"][0]["artifact"]["unresolved"] = ["review_required"]
    catalog["stage_digests"] = {x["stage"]:canonical_digest(x["artifact"]) for x in result["records"][:4]}
    with pytest.raises((ValueError, HarnessContractError)):
        bridge_explicit_synthetic_catalog(result, catalog)
