"""Closed synthetic HTTP tests; run ONLY on a disposable internal DB network."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio

from src.db.models import ImportSession, SyntheticDispatchApproval
from src.services.ai_usage_budget import RateManifest
from src.services.fake_http_comparison import replay_preflight_http, fixed_http_record
from src.services.import_harness_contract import canonical_digest
from src.services.offline_comparison_adapters import METHODS, freeze_contract
from src.services.preflight_dispatch import PreflightDispatchBudgetService
from test_drawing_correspondence_harness import persistent_correspondence, persist
from test_offline_comparison_adapters import configurations


@pytest_asyncio.fixture
async def http_env(persistent_correspondence):
    env = persistent_correspondence
    await persist(env)
    rate = RateManifest("fixed-v1", "mock-v1", Decimal(1), Decimal(2))
    from src.services.persistent_ai_budget import _rate
    configs = configurations()
    for config in configs.values():
        config["source_manifest"] = deepcopy(env["request"]["source_manifest"])
        config["model"] = {"provider": "mock", "model_snapshot": "mock-v1", "parameters": {}}
        config["budget"] = {"currency": "USD", "total_limit": "4", "per_attempt_limit": "1",
                            "max_attempts": 4, "rate_sha256": canonical_digest(_rate(rate))}
    contract = freeze_contract(configs)
    svc = PreflightDispatchBudgetService(env["factory"], correspondence=env["service"],
        actor_id=env["ctx"]["actor_id"], dispatch_contract_digest=contract["contract_digest"],
        source_manifest=env["request"]["source_manifest"], synthetic_only=True)
    created = await svc.create(budget_id=uuid4(), session_id=env["ctx"]["session_id"],
        organization_id=env["ctx"]["organization_id"], authorization_id="fixture-" + uuid4().hex,
        provider="mock", rate=rate, total_limit=Decimal("4"),
        per_attempt_limit=Decimal("1"), max_attempts=4)
    ctx = {**created, "organization_id": env["ctx"]["organization_id"]}
    async with env["factory"]() as db:
        row = await db.get(ImportSession, env["ctx"]["session_id"])
        generation = row.extraction_metadata["harness"]["generation"]
        correspondence_digest = row.extraction_metadata["correspondence"]["content_digest"]
    await svc.create_fixture_approval(**ctx, expected_generation=generation,
        expected_correspondence_digest=correspondence_digest,
        expected_dispatch_contract_digest=contract["contract_digest"],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        evidence="synthetic-fixture-explicit")
    return dict(env=env, service=svc, ctx=ctx, configs=configs, contract=contract)


async def replay(e, *, method="current_bulk", attempt="a", outcome="success", **overrides):
    args = dict(service=e["service"], budget_context=e["ctx"], contract=e["contract"],
        method=method, configuration=e["configs"][method], attempt_id=attempt, request_id="r",
        upper_bound=Decimal("1"), outcome=outcome)
    args.update(overrides)
    return await replay_preflight_http(**args)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", METHODS)
async def test_four_arms_only_record_fixed_data_after_committed_claim(http_env, method):
    result = await replay(http_env, method=method)
    assert result["mock_calls"] == 1 and result["provider_calls"] == 0
    assert [r["event"] for r in result["trace"]] == [
        "contract_bound", "reservation_committed", "claim_committed",
        "fixed_local_http_record", "fixed_synthetic_usage_settled"]
    assert result["real_method_status"] == "not_run" and result["real_metrics"] is None
    assert result["actual_billed_usd"] is None and not result["adoption_permitted"]
    assert result["response"]["extraction_status"] == "not_run"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["429", "529", "timeout", "commit_unknown"])
async def test_unknown_holds_reservation_and_never_retries_automatically(http_env, outcome):
    result = await replay(http_env, outcome=outcome)
    assert result["mock_calls"] == (0 if outcome == "commit_unknown" else 1)
    assert result["response"] is None
    snapshot = await http_env["service"].snapshot(**http_env["ctx"])
    assert snapshot["unknown_held_usd"] == Decimal("1")
    assert snapshot["estimated_total_usd"] is None
    second = await replay(http_env, outcome=outcome)
    assert second["mock_calls"] == 0 and second["status"] == "not_dispatched"
    with pytest.raises(ValueError, match="conflicting attempt replay"):
        await replay(http_env, outcome="success")
    retry = await replay(http_env, attempt="retry", outcome="success")
    assert retry["mock_calls"] == 1
    assert (await http_env["service"].snapshot(**http_env["ctx"]))["committed_upper_bound_usd"] == 2


@pytest.mark.asyncio
async def test_parallel_same_attempt_has_one_fixed_record(http_env):
    results = await asyncio.gather(*(replay(http_env) for _ in range(6)))
    assert sum(r["mock_calls"] for r in results) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["revoke", "expire", "source", "pause"])
async def test_preflight_change_blocks_before_recorder(http_env, change):
    e = http_env
    if change == "revoke":
        await e["service"].revoke_fixture_approval(
            authorization_id=e["ctx"]["binding"]["authorization_id"],
            organization_id=e["ctx"]["organization_id"])
    elif change == "expire":
        async with e["env"]["factory"]() as db, db.begin():
            from sqlalchemy import select
            row = await db.scalar(select(SyntheticDispatchApproval).where(
                SyntheticDispatchApproval.authorization_id == e["ctx"]["binding"]["authorization_id"]))
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    elif change == "source":
        e["env"]["paths"][1].write_bytes(b"synthetic replacement")
    else:
        view = await e["env"]["service"].inspect(**e["env"]["ctx"])
        await e["env"]["service"].control(**e["env"]["ctx"],
            expected_version=view["version"], action="pause")
    with pytest.raises(ValueError):
        await replay(e)
    snapshot = await e["service"].snapshot(**e["ctx"])
    assert snapshot["attempts"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["model", "source_manifest", "calculation_rules_sha256", "prompt_sha256"])
async def test_valid_but_different_contract_cannot_use_old_approval(http_env, field):
    configs = deepcopy(http_env["configs"])
    for i, config in enumerate(configs.values()):
        if field == "model": config[field]["parameters"] = {"temperature": 0}
        elif field == "source_manifest": config[field][0]["revision_id"] = "different"
        elif field == "prompt_sha256": config[field] = ("c" if i == 0 else "d") * 64
        else: config[field] = "f" * 64
    contract = freeze_contract(configs)
    with pytest.raises(ValueError, match="dispatch_contract_mismatch"):
        await replay(http_env, contract=contract, configuration=configs["current_bulk"])


@pytest.mark.parametrize("bad", [lambda: None, {}, "https://example.invalid", "api-key", None])
def test_recorder_has_no_transport_or_key_input(bad):
    with pytest.raises(ValueError):
        fixed_http_record(outcome=bad, payload_digest="a" * 64, attempt_id="a")
