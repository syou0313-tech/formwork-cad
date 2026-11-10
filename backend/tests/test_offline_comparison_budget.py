"""Persistent claim to fixed data adapter; isolated disposable PostgreSQL only."""
import asyncio
from copy import deepcopy
from decimal import Decimal
import pytest
from test_persistent_ai_budget import durable_budget
from test_offline_comparison_adapters import configurations
from src.services.offline_comparison_adapters import METHODS, freeze_contract, replay_budgeted_fixed_response
from src.services.import_harness_contract import canonical_digest


def bound_configs(ctx):
    configs = configurations()
    for config in configs.values():
        config["model"].update(provider="mock", model_snapshot="mock-v1")
        config["budget"].update(total_limit="1", per_attempt_limit="0.6", max_attempts=2,
            rate_sha256=canonical_digest(ctx["binding"]["rate"]))
    return configs


def arguments(service, ctx):
    configs = bound_configs(ctx)
    return dict(service=service, budget_context=ctx, contract=freeze_contract(configs),
        method="current_bulk", configuration=configs["current_bulk"],
        attempt_id="mock-attempt", request_id="mock-request", upper_bound=Decimal("0.2"),
        response={"kind": "synthetic_fixture", "unresolved": ["not_real_extraction"]})


@pytest.mark.asyncio
async def test_four_arms_fixed_mock_share_contract_and_persistent_budget(durable_budget):
    service, ctx, _ = durable_budget
    configs = bound_configs(ctx); contract = freeze_contract(configs)
    results = []
    for method in METHODS:
        args = arguments(service, ctx)
        args.update(contract=contract, method=method, configuration=configs[method],
                    attempt_id=method, request_id=method)
        results.append(await replay_budgeted_fixed_response(**args))
    assert sum(r["mock_calls"] for r in results) == 4
    assert all(r["provider_calls"] == 0 and r["real_method_status"] == "not_run" for r in results)
    snapshot = await service.snapshot(**ctx)
    assert snapshot["committed_upper_bound_usd"] == Decimal("0.8")
    assert len(snapshot["attempts"]) == 4
    assert snapshot["actual_billed_usd"] is None


@pytest.mark.asyncio
async def test_parallel_and_repeat_fixed_response_only_replayed_once(durable_budget):
    service, ctx, _ = durable_budget
    args = arguments(service, ctx)
    results = await asyncio.gather(*(replay_budgeted_fixed_response(**args) for _ in range(4)))
    assert sum(r["mock_calls"] for r in results) == 1
    assert sum(r["response"] is not None for r in results) == 1
    again = await replay_budgeted_fixed_response(**args)
    assert again["response"] is None and again["mock_calls"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["model", "rate", "source", "total", "attempt", "max_attempts"])
async def test_contract_ledger_mismatch_rejected_before_reservation(durable_budget, change):
    service, ctx, _ = durable_budget
    args = arguments(service, ctx); configs = bound_configs(ctx)
    for config in configs.values():
        if change == "model": config["model"]["model_snapshot"] = "different"
        elif change == "rate": config["budget"]["rate_sha256"] = "0"*64
        elif change == "source": config["source_manifest"][0]["source_sha256"] = "0"*64
        elif change == "total": config["budget"]["total_limit"] = "2"
        elif change == "attempt": config["budget"]["per_attempt_limit"] = "0.5"
        else: config["budget"]["max_attempts"] = 3
    args.update(contract=freeze_contract(configs), configuration=configs["current_bulk"])
    with pytest.raises(ValueError, match="ledger_"):
        await replay_budgeted_fixed_response(**args)
    assert not (await service.snapshot(**ctx))["attempts"]


@pytest.mark.asyncio
async def test_changed_payload_not_silently_replayed(durable_budget):
    service, ctx, _ = durable_budget
    args = arguments(service, ctx)
    await replay_budgeted_fixed_response(**args)
    args["response"] = {"changed": True}
    with pytest.raises(ValueError): await replay_budgeted_fixed_response(**args)
    assert len((await service.snapshot(**ctx))["attempts"]) == 1


@pytest.mark.asyncio
async def test_caller_mutation_during_await_cannot_change_validated_payload(durable_budget, monkeypatch):
    service, ctx, _ = durable_budget
    args = arguments(service, ctx)
    expected = canonical_digest({"contract_digest": args["contract"]["contract_digest"],
        "method": args["method"], "configuration": args["configuration"], "response": args["response"],
        "usage_origin": "fixed_synthetic_counts_not_token_measurement"})
    original_snapshot = service.snapshot
    async def mutate_after_snapshot(**kwargs):
        result = await original_snapshot(**kwargs)
        args["configuration"]["model"]["model_snapshot"] = "different"
        args["response"]["unresolved"] = []
        args["budget_context"]["binding"]["provider"] = "different"
        return result
    monkeypatch.setattr(service, "snapshot", mutate_after_snapshot)
    result = await replay_budgeted_fixed_response(**args)
    assert result["payload_digest"] == expected
    assert result["response"]["unresolved"] == ["not_real_extraction"]
