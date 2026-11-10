"""Synthetic DB preflight tests. Run only with the isolated database runner."""
import asyncio
from datetime import timedelta
from decimal import Decimal, localcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, func

from test_drawing_correspondence_harness import persistent_correspondence, persist
from src.db.models import ImportSession, SyntheticDispatchApproval
from src.services.ai_usage_budget import RateManifest
from src.services.preflight_dispatch import PreflightDispatchBudgetService


@pytest_asyncio.fixture
async def preflight(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    service = PreflightDispatchBudgetService(
        env["factory"], correspondence=env["service"], actor_id=env["ctx"]["actor_id"],
        dispatch_contract_digest="c"*64, source_manifest=env["request"]["source_manifest"],
        synthetic_only=True)
    rate = RateManifest("synthetic-model", "synthetic-rate", Decimal("1"), Decimal("2"))
    created = await service.create(
        budget_id=uuid4(), session_id=env["ctx"]["session_id"],
        organization_id=env["ctx"]["organization_id"], authorization_id=str(uuid4()),
        provider="synthetic", rate=rate, total_limit=Decimal("2"),
        per_attempt_limit=Decimal("1"), max_attempts=2)
    ctx = dict(budget_id=created["budget_id"], binding=created["binding"],
               organization_id=env["ctx"]["organization_id"])
    async with env["factory"]() as db:
        row = await db.get(ImportSession, env["ctx"]["session_id"])
        digest = row.extraction_metadata["correspondence"]["content_digest"]
        now = await db.scalar(select(func.clock_timestamp()))
    approval = dict(**ctx, expected_generation=view["generation"],
        expected_correspondence_digest=digest, expected_dispatch_contract_digest="c"*64,
        expires_at=now+timedelta(hours=1), evidence="synthetic-fixture-explicit")
    return env, service, ctx, approval


async def reserve(service, ctx, attempt="a"):
    return await service.reserve(**ctx, contract_digest="c"*64, attempt_id=attempt,
        request_id="r", payload_sha256="b"*64, upper_bound=Decimal("0.5"))


@pytest.mark.asyncio
async def test_missing_approval_blocks_without_spending(preflight):
    _, svc, ctx, _ = preflight
    with pytest.raises(ValueError, match="APPROVAL"):
        await reserve(svc, ctx)
    assert (await svc.snapshot(**ctx))["committed_upper_bound_usd"] == 0


@pytest.mark.asyncio
async def test_commit_claim_once_and_revocation_holds(preflight):
    _, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    await reserve(svc, ctx)
    assert sum(await asyncio.gather(*(svc.claim(**ctx, contract_digest="c"*64, attempt_id="a") for _ in range(4)))) == 1
    await svc.revoke_fixture_approval(authorization_id=ctx["binding"]["authorization_id"], organization_id=ctx["organization_id"])
    with pytest.raises(ValueError, match="REVOKED"):
        await reserve(svc, ctx, "b")
    assert (await svc.snapshot(**ctx))["unknown_held_usd"] == Decimal("0.5")


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["bytes", "pause", "expiry", "contract"])
async def test_changes_fence_claim_without_refund(preflight, change):
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    await reserve(svc, ctx)
    if change == "bytes":
        env["paths"][1].write_bytes(b"changed synthetic bytes")
    elif change == "pause":
        async with env["factory"]() as db:
            row = await db.get(ImportSession, env["ctx"]["session_id"])
            version = row.version
        await env["service"].control(**env["ctx"], expected_version=version, action="pause")
    elif change == "expiry":
        async with env["factory"]() as db, db.begin():
            record = await db.get(SyntheticDispatchApproval, ctx["binding"]["authorization_id"])
            record.expires_at = await db.scalar(select(func.clock_timestamp()))
    with pytest.raises(ValueError):
        await svc.claim(**ctx, contract_digest=("d" if change == "contract" else "c")*64, attempt_id="a")
    snap = await svc.snapshot(**ctx)
    assert snap["reserved_usd"] == Decimal("0.5") and snap["attempts"][0]["state"] == "reserved"


@pytest.mark.asyncio
async def test_expired_or_mismatched_fixture_not_created(preflight):
    _, svc, _, approval = preflight
    for changed in (dict(expected_dispatch_contract_digest="d"*64),
                    dict(expected_generation=999), dict(evidence="real-user-approved")):
        with pytest.raises(ValueError):
            await svc.create_fixture_approval(**{**approval, **changed})


def test_exact_decimal_scope_with_low_precision():
    row = SimpleNamespace(total_limit=Decimal("12345678901234567890.123400"),
                          per_attempt_limit=Decimal("10"), max_attempts=3)
    with localcontext() as ctx:
        ctx.prec = 2
        assert PreflightDispatchBudgetService._limits(row) == dict(
            total_limit="12345678901234567890.1234", per_attempt_limit="10", max_attempts=3)


@pytest.mark.asyncio
async def test_mixed_ledger_gate_lock_order_finishes(preflight):
    from src.services.persistent_ai_budget import PersistentBudgetService
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    plain = PersistentBudgetService(env["factory"])
    async def legacy():
        return await plain.reserve(**ctx, attempt_id="legacy", request_id="other",
            payload_sha256="b"*64, upper_bound=Decimal("0.5"))
    results = await asyncio.wait_for(asyncio.gather(reserve(svc, ctx), legacy()), timeout=10)
    assert len(results) == 2
    assert (await svc.snapshot(**ctx))["committed_upper_bound_usd"] == Decimal("1")


@pytest.mark.asyncio
async def test_source_manifest_public_copy_cannot_mutate_gate(preflight):
    _, svc, _, _ = preflight
    original = svc.source_manifest
    changed = svc.source_manifest
    changed[0]["source_sha256"] = "f"*64
    assert svc.source_manifest == original
    with pytest.raises(AttributeError):
        svc.dispatch_contract_digest = "e"*64
