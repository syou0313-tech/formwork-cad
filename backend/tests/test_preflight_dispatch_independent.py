"""Independent adversarial checks: synthetic isolated DB and fixed recorder only."""
import asyncio
from copy import deepcopy
from decimal import Decimal, localcontext
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from test_drawing_correspondence_harness import persistent_correspondence
from test_preflight_dispatch import preflight, reserve
from test_fake_http_comparison import http_env, replay
from src.db.models import AIBudget, AIBudgetAttempt, ImportSession, SyntheticDispatchApproval
from src.services.preflight_dispatch import PreflightDispatchBudgetService


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["actor_id", "organization_id", "budget_id", "evidence"])
async def test_independent_tampered_approval_scope_never_reserves(preflight, field):
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    async with env["factory"]() as db, db.begin():
        row = await db.get(SyntheticDispatchApproval, ctx["binding"]["authorization_id"])
        # Existing valid FK values are unnecessary for actor/org: mutate service
        # identity there so the stored fixture remains internally consistent.
        if field == "actor_id": svc.actor_id = uuid4()
        elif field == "organization_id": ctx = {**ctx, "organization_id": uuid4()}
        elif field == "budget_id": ctx = {**ctx, "budget_id": uuid4()}
        else: row.evidence = "approved-by-untrusted-caller"
    with pytest.raises(ValueError, match="APPROVAL_SCOPE"):
        await reserve(svc, ctx)
    async with env["factory"]() as db:
        assert list(await db.scalars(select(AIBudgetAttempt))) == []


@pytest.mark.asyncio
async def test_independent_revoke_lock_winner_fences_waiting_claim(preflight):
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    await reserve(svc, ctx)
    async with env["factory"]() as db, db.begin():
        row = await db.scalar(select(SyntheticDispatchApproval).where(
            SyntheticDispatchApproval.authorization_id == ctx["binding"]["authorization_id"]).with_for_update())
        from datetime import datetime, timezone
        row.revoked_at = datetime.now(timezone.utc)
        task = asyncio.create_task(svc.claim(**ctx, contract_digest="c"*64, attempt_id="a"))
        await asyncio.sleep(0.03)
        assert not task.done()
    with pytest.raises(ValueError, match="REVOKED"):
        await asyncio.wait_for(task, 5)
    assert (await svc.snapshot(**ctx))["reserved_usd"] == Decimal(".5")


@pytest.mark.asyncio
async def test_independent_pause_resume_cannot_revive_approval(preflight):
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    await reserve(svc, ctx)
    view = await env["service"].inspect(**env["ctx"])
    paused = await env["service"].control(**env["ctx"], expected_version=view["version"], action="pause")
    await env["service"].control(**env["ctx"], expected_version=paused["version"], action="resume")
    with pytest.raises(ValueError):
        await svc.claim(**ctx, contract_digest="c"*64, attempt_id="a")
    assert (await svc.snapshot(**ctx))["attempts"][0]["state"] == "reserved"


@pytest.mark.asyncio
async def test_independent_manifest_property_cannot_mutate_scope(preflight):
    env, svc, ctx, approval = preflight
    manifest = svc.source_manifest
    manifest[1]["revision_id"] = "forged-revision"
    assert svc.source_manifest == env["request"]["source_manifest"]
    await svc.create_fixture_approval(**approval)
    await reserve(svc, ctx)
    assert await svc.claim(**ctx, contract_digest="c"*64, attempt_id="a")


@pytest.mark.asyncio
async def test_independent_small_limit_change_not_hidden_by_decimal_precision(preflight):
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    async with env["factory"]() as db, db.begin():
        row = await db.get(AIBudget, ctx["budget_id"])
        row.total_limit = Decimal("2.000000000000000000000001")
    with localcontext() as decimal_context:
        decimal_context.prec = 2
        with pytest.raises(ValueError, match="SNAPSHOT_CHANGED"):
            await reserve(svc, ctx)


@pytest.mark.asyncio
async def test_independent_claim_commit_rollback_has_no_recorder_call(http_env, monkeypatch):
    import src.services.fake_http_comparison as adapter
    calls = []
    original = adapter.fixed_http_record
    def record(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)
    monkeypatch.setattr(adapter, "fixed_http_record", record)
    def fail_claim_commit(session):
        if any(isinstance(row, AIBudgetAttempt) and row.state == "claimed" for row in session.dirty):
            raise RuntimeError("synthetic precommit rollback")
    event.listen(Session, "before_commit", fail_claim_commit)
    try:
        with pytest.raises(RuntimeError, match="precommit rollback"):
            await replay(http_env)
    finally:
        event.remove(Session, "before_commit", fail_claim_commit)
    assert calls == []
    snapshot = await http_env["service"].snapshot(**http_env["ctx"])
    assert snapshot["reserved_usd"] == Decimal(1)
    assert snapshot["attempts"][0]["state"] == "reserved"


@pytest.mark.asyncio
async def test_independent_source_changed_between_reserve_claim_no_record(http_env, monkeypatch):
    import src.services.fake_http_comparison as adapter
    svc = http_env["service"]
    original = svc.claim
    async def change_then_claim(**kwargs):
        http_env["env"]["paths"][1].write_bytes(b"independent synthetic replacement")
        return await original(**kwargs)
    monkeypatch.setattr(svc, "claim", change_then_claim)
    def forbidden(**kwargs):
        pytest.fail("recorder called despite source replacement")
    monkeypatch.setattr(adapter, "fixed_http_record", forbidden)
    with pytest.raises(ValueError):
        await replay(http_env)
    assert (await svc.snapshot(**http_env["ctx"]))["reserved_usd"] == Decimal(1)


@pytest.mark.asyncio
async def test_independent_429_retry_cap_keeps_all_unknown_holds(http_env):
    for number in range(4):
        result = await replay(http_env, attempt=f"retry-{number}", outcome="429")
        assert result["mock_calls"] == 1
    with pytest.raises(ValueError, match="cap exceeded"):
        await replay(http_env, attempt="retry-4", outcome="success")
    snapshot = await http_env["service"].snapshot(**http_env["ctx"])
    assert snapshot["unknown_held_usd"] == Decimal(4)
    assert snapshot["actual_billed_usd"] is None and snapshot["estimated_total_usd"] is None
    assert len(snapshot["attempts"]) == 4


@pytest.mark.asyncio
async def test_independent_caller_mutation_after_first_await_uses_frozen_contract(http_env, monkeypatch):
    svc = http_env["service"]
    original = svc.snapshot
    digest = http_env["contract"]["contract_digest"]
    async def mutate_after_snapshot(**kwargs):
        result = await original(**kwargs)
        http_env["configs"]["current_bulk"]["model"]["parameters"]["temperature"] = 1
        http_env["contract"]["configurations"]["current_bulk"]["source_manifest"][0]["revision_id"] = "changed-after-await"
        return result
    monkeypatch.setattr(svc, "snapshot", mutate_after_snapshot)
    result = await replay(http_env)
    assert result["mock_calls"] == 1 and result["contract_digest"] == digest


@pytest.mark.asyncio
async def test_independent_db_rejects_non_synthetic_approval(preflight):
    from sqlalchemy.exc import IntegrityError
    env, svc, ctx, approval = preflight
    await svc.create_fixture_approval(**approval)
    with pytest.raises(IntegrityError):
        async with env["factory"]() as db, db.begin():
            row = await db.get(SyntheticDispatchApproval, ctx["binding"]["authorization_id"])
            row.synthetic_only = False
    async with env["factory"]() as db:
        row = await db.get(SyntheticDispatchApproval, ctx["binding"]["authorization_id"])
        assert row.synthetic_only is True
