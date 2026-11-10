"""Synthetic PostgreSQL tests. Only run in isolated disposable database."""
import asyncio
from copy import deepcopy
from decimal import Decimal, localcontext
import json
import os
import sys
from uuid import uuid4
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker
from src.db.models import Project, Floor, ImportSession
from src.services.ai_usage_budget import RateManifest, Usage
from src.services.persistent_ai_budget import PersistentBudgetService


@pytest_asyncio.fixture
async def durable_budget(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), organization_id=test_organization.id, created_by=test_user.id, name="Synthetic budget")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    async_db_session.add(project)
    await async_db_session.flush()
    async_db_session.add(floor)
    await async_db_session.flush()
    session = ImportSession(id=uuid4(), organization_id=test_organization.id, project_id=project.id,
                            floor_id=floor.id, created_by=test_user.id, source_sha256="a"*64)
    async_db_session.add(session)
    await async_db_session.commit()
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    svc = PersistentBudgetService(factory)
    created = await svc.create(budget_id=uuid4(), session_id=session.id, organization_id=test_organization.id,
        authorization_id="synthetic-only-no-live-grant", provider="mock", rate=RateManifest("fixed-v1", "mock-v1", Decimal(1), Decimal(2)),
        total_limit=Decimal("1"), per_attempt_limit=Decimal("0.6"), max_attempts=2)
    ctx = dict(created, organization_id=test_organization.id)
    return svc, ctx, factory


async def reserve(svc, ctx, attempt="a", request="r", amount="0.4", payload="b"*64):
    return await svc.reserve(**ctx, attempt_id=attempt, request_id=request, payload_sha256=payload, upper_bound=Decimal(amount))


@pytest.mark.asyncio
async def test_reserve_restart_claim_and_settlement_are_idempotent(durable_budget):
    svc, ctx, factory = durable_budget
    await reserve(svc, ctx)
    resumed = PersistentBudgetService(factory)
    assert (await reserve(resumed, ctx))["state"] == "reserved"
    assert await resumed.claim(**ctx, attempt_id="a")
    assert not await svc.claim(**ctx, attempt_id="a")
    await resumed.settle(**ctx, attempt_id="a", usage=Usage(100,20))
    await svc.settle(**ctx, attempt_id="a", usage=Usage(100,20))
    snap = await svc.snapshot(**ctx)
    assert snap["committed_upper_bound_usd"] == Decimal("0.4")
    assert snap["known_estimated_subtotal_usd"] == Decimal("0.00014")
    assert snap["actual_billed_usd"] is None
    with pytest.raises(ValueError, match="conflicting settlement"):
        await svc.settle(**ctx, attempt_id="a", usage=Usage(101,20))


@pytest.mark.asyncio
async def test_unknown_and_claimed_crash_hold_money_and_do_not_reclaim(durable_budget):
    svc, ctx, factory = durable_budget
    await reserve(svc, ctx)
    await svc.claim(**ctx, attempt_id="a")
    resumed = PersistentBudgetService(factory)
    snap = await resumed.snapshot(**ctx)
    assert snap["estimated_total_usd"] is None and snap["unknown_held_usd"] == Decimal("0.4")
    assert not await resumed.claim(**ctx, attempt_id="a")
    await resumed.mark_unknown(**ctx, attempt_id="a")
    assert not await resumed.claim(**ctx, attempt_id="a")
    await reserve(svc, ctx, "retry", amount="0.4")
    with pytest.raises(ValueError): await reserve(svc, ctx, "third", amount="0.1")
    assert (await svc.snapshot(**ctx))["committed_upper_bound_usd"] == Decimal("0.8")


@pytest.mark.asyncio
async def test_parallel_budget_reservations_cannot_exceed_limit(durable_budget):
    svc, ctx, _ = durable_budget
    results = await asyncio.gather(*(reserve(svc, ctx, f"a{i}", f"r{i}", "0.6") for i in range(8)), return_exceptions=True)
    assert sum(not isinstance(r, Exception) for r in results) == 1
    assert (await svc.snapshot(**ctx))["committed_upper_bound_usd"] == Decimal("0.6")


@pytest.mark.asyncio
async def test_same_attempt_parallel_claim_only_one_winner(durable_budget):
    svc, ctx, _ = durable_budget
    await asyncio.gather(*(reserve(svc, ctx) for _ in range(8)))
    assert sum(await asyncio.gather(*(svc.claim(**ctx, attempt_id="a") for _ in range(8)))) == 1
    assert len((await svc.snapshot(**ctx))["attempts"]) == 1


@pytest.mark.asyncio
async def test_overrun_blocks_all_new_reservations_without_double_counting(durable_budget):
    svc, ctx, _ = durable_budget
    await reserve(svc, ctx)
    await svc.claim(**ctx, attempt_id="a")
    with localcontext() as dc:
        dc.prec = 2
        await svc.settle(**ctx, attempt_id="a", usage=Usage(500000, 0))
    await svc.settle(**ctx, attempt_id="a", usage=Usage(500000, 0))
    snap = await svc.snapshot(**ctx)
    assert snap["blocked_by_overrun"] and snap["committed_upper_bound_usd"] == Decimal("0.5")
    with pytest.raises(ValueError, match="overrun"): await reserve(svc, ctx, "b", "new", "0.1")


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["organization_id", "provider", "authorization_id", "source_sha256", "rate"])
async def test_binding_changes_rejected(durable_budget, field):
    svc, ctx, _ = durable_budget
    tampered = deepcopy(ctx)
    tampered["binding"][field] = "tampered"
    with pytest.raises(ValueError, match="binding"): await reserve(svc, tampered)
    wrong_org = {**ctx, "organization_id": uuid4()}
    with pytest.raises(ValueError, match="binding"): await svc.snapshot(**wrong_org)


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("version",2), ("source_sha256","c"*64), ("status","CANCELLED")])
async def test_session_mutations_fence_claim_but_keep_accounting(durable_budget, field, value):
    svc, ctx, factory = durable_budget
    await reserve(svc, ctx)
    async with factory() as db, db.begin():
        from uuid import UUID
        row = await db.get(ImportSession, UUID(ctx["binding"]["session_id"]))
        setattr(row, field, value)
    with pytest.raises(ValueError, match="inactive"): await svc.claim(**ctx, attempt_id="a")
    assert (await svc.snapshot(**ctx))["committed_upper_bound_usd"] == Decimal("0.4")


@pytest.mark.asyncio
async def test_attempt_payload_and_request_replay_are_immutable(durable_budget):
    svc, ctx, _ = durable_budget
    await reserve(svc, ctx)
    with pytest.raises(ValueError): await reserve(svc, ctx, payload="c"*64)
    with pytest.raises(ValueError): await reserve(svc, ctx, request="other")
    with pytest.raises(ValueError): await reserve(svc, ctx, amount="0.3")


_PROCESS = r"""
import asyncio,json,sys
from decimal import Decimal
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
from sqlalchemy.pool import NullPool
from src.services.persistent_ai_budget import PersistentBudgetService
async def main():
    url, raw, attempt = sys.argv[1:]
    ctx=json.loads(raw)
    ctx['budget_id']=UUID(ctx['budget_id']);ctx['organization_id']=UUID(ctx['organization_id'])
    engine=create_async_engine(url,poolclass=NullPool)
    svc=PersistentBudgetService(async_sessionmaker(engine,expire_on_commit=False))
    try:
        await svc.reserve(**ctx,attempt_id=attempt,request_id=attempt,payload_sha256='d'*64,upper_bound=Decimal('0.6'))
        print('reserved')
    except ValueError:
        print('blocked')
    finally:
        await engine.dispose()
asyncio.run(main())
"""


@pytest.mark.asyncio
async def test_independent_processes_compete_atomically(durable_budget):
    svc, ctx, factory = durable_budget
    async with factory() as db:
        url = db.bind.url.render_as_string(hide_password=False)
    async def run(i):
        child = await asyncio.create_subprocess_exec(sys.executable, "-c", _PROCESS, url,
            json.dumps(ctx, default=str), f"process-{i}", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await child.communicate()
        assert child.returncode == 0, err.decode()
        return out.decode().strip()
    outcomes = await asyncio.gather(*(run(i) for i in range(4)))
    assert outcomes.count("reserved") == 1 and outcomes.count("blocked") == 3
    assert (await svc.snapshot(**ctx))["committed_upper_bound_usd"] == Decimal("0.6")
