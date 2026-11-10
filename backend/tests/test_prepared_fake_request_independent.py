"""Independent adversarial checks; synthetic sources and disposable DB only."""
from copy import deepcopy
import json
import pytest
from src.services.prepared_fake_request import PreparedFakeRequest, prepare_fake_request, bind_prepared_contract
from test_prepared_fake_request import inputs, bound, prepared_env, replay, persistent_correspondence

@pytest.mark.parametrize("mutation", ["gap", "overlap_gap", "page_bool", "extra_page", "source_order", "missing_rate", "cost_zero", "cost_negative", "cost_infinity", "cost_tiny", "budget_under", "real_model"])
def test_independent_invalid_preparation(mutation):
    data = inputs()
    if mutation == "gap": data["render_plan"][0]["tiles"][0][2] = 31
    elif mutation == "overlap_gap":
        data["render_plan"][0]["tiles"] = [[0,0,32,32], [1,0,33,32], [0,32,32,64], [32,32,64,64]]
    elif mutation == "page_bool": data["source_manifest"][0]["page_count"] = True
    elif mutation == "extra_page": data["render_plan"].append(deepcopy(data["render_plan"][0]))
    elif mutation == "source_order": data["source_snapshots"] = tuple(reversed(data["source_snapshots"]))
    elif mutation == "missing_rate": data["cost_plan"]["budget"]["rate_sha256"] = None
    elif mutation == "cost_zero": data["cost_plan"]["upper_bound"] = "0"
    elif mutation == "cost_negative": data["cost_plan"]["upper_bound"] = "-1"
    elif mutation == "cost_infinity": data["cost_plan"]["upper_bound"] = "Infinity"
    elif mutation == "cost_tiny": data["cost_plan"]["upper_bound"] = "1e-1000000"
    elif mutation == "budget_under": data["cost_plan"]["budget"]["total_limit"] = "3.9999999999999999999999999"
    elif mutation == "real_model": data["model_cap"]["provider"] = "anthropic"
    with pytest.raises(ValueError): prepare_fake_request(**data)

def test_independent_all_mutable_inputs_detached():
    data = inputs(); prepared, contract = bound(data)
    before = prepared.canonical_body, prepared.digest
    data["source_manifest"][0]["revision_id"] = "changed"
    data["model_cap"]["max_width"] = 1
    data["cost_plan"]["budget"]["total_limit"] = "100"
    data["render_plan"][0]["tiles"][0][2] = 1
    assert (prepared.canonical_body, prepared.digest) == before
    assert bind_prepared_contract(prepared, contract["configurations"]) == contract

def test_independent_forged_snapshot_bytes_rejected():
    prepared, contract = bound(inputs())
    forged = PreparedFakeRequest(prepared.canonical_body, (b"different bytes", prepared.source_snapshots[1]))
    with pytest.raises(ValueError, match="fixed_synthetic_bytes_only"):
        bind_prepared_contract(forged, contract["configurations"])

@pytest.mark.asyncio
async def test_independent_source_change_between_reserve_and_claim(prepared_env, monkeypatch):
    e = prepared_env
    await e["service"].create_fixture_approval(**e["approval"])
    original = e["service"].reserve
    async def changed(**kwargs):
        value = await original(**kwargs)
        e["env"]["paths"][0].write_bytes(b"synthetic changed after reserve")
        return value
    monkeypatch.setattr(e["service"], "reserve", changed)
    with pytest.raises(ValueError): await replay(e)
    attempts = (await e["service"].snapshot(**e["ctx"]))["attempts"]
    assert len(attempts) == 1 and attempts[0]["state"] == "reserved"

@pytest.mark.asyncio
async def test_independent_contract_mutation_after_reserve_is_detached(prepared_env, monkeypatch):
    e = prepared_env
    await e["service"].create_fixture_approval(**e["approval"])
    expected = e["prepared"].digest
    original = e["service"].reserve
    async def changed(**kwargs):
        value = await original(**kwargs)
        e["contract"]["configurations"]["current_bulk"]["preprocessing_sha256"] = "0" * 64
        return value
    monkeypatch.setattr(e["service"], "reserve", changed)
    result = await replay(e)
    assert result["prepared_digest"] == expected and result["mock_calls"] == 1
    assert result["provider_calls"] == 0 and result["real_method_status"] == "not_run"
    assert result["adoption_permitted"] is False and result["real_render_verified"] is False

@pytest.mark.asyncio
async def test_independent_postclaim_change_is_not_recall_guarantee(prepared_env, monkeypatch):
    e = prepared_env
    await e["service"].create_fixture_approval(**e["approval"])
    expected = e["prepared"].source_snapshots
    original = e["service"].claim
    async def changed(**kwargs):
        value = await original(**kwargs)
        e["env"]["paths"][0].write_bytes(b"synthetic postclaim replacement")
        return value
    monkeypatch.setattr(e["service"], "claim", changed)
    result = await replay(e)
    assert result["mock_calls"] == 1 and result["provider_calls"] == 0
    assert e["prepared"].source_snapshots == expected
    assert result["snapshot_origin"] == "fixed_synthetic_bytes_only"
