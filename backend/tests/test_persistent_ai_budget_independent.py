"""Independent adversarial rehearsal; synthetic disposable PostgreSQL only."""
import asyncio
from copy import deepcopy
from decimal import Decimal as D, localcontext
from uuid import uuid4
import pytest
from test_import_harness_service import setup_harness
from src.services.persistent_ai_budget import PersistentBudgetService
from src.services.ai_usage_budget import RateManifest, Usage
from src.db.models import ImportSession

async def ledger(setup_harness, *, cap="1", per="1", attempts=10, rate=None):
    _, start, _, factory = setup_harness
    service=PersistentBudgetService(factory)
    rate=rate or RateManifest("synthetic-v1","synthetic-model",D(1),D(2))
    created=await service.create(budget_id=uuid4(),session_id=start["session_id"],
        organization_id=start["organization_id"],authorization_id="synthetic-auth",provider="synthetic",
        rate=rate,total_limit=D(cap),per_attempt_limit=D(per),max_attempts=attempts)
    ctx={**created,"organization_id":start["organization_id"]}
    return service,ctx,factory,start

async def reserve(service,ctx,ident,bound="1",request="r"):
    return await service.reserve(**ctx,attempt_id=ident,request_id=request,
                                 payload_sha256="a"*64,upper_bound=D(bound))

@pytest.mark.asyncio
async def test_independent_ten_sessions_cannot_overreserve(setup_harness):
    service,ctx,factory,_=await ledger(setup_harness)
    results=await asyncio.gather(*(reserve(PersistentBudgetService(factory),ctx,str(i),"0.26") for i in range(10)),return_exceptions=True)
    assert sum(isinstance(x,dict) for x in results)==3
    snap=await service.snapshot(**ctx)
    assert snap["committed_upper_bound_usd"]==D(".78")
    assert snap["estimated_total_usd"] is None

@pytest.mark.asyncio
async def test_independent_conflicting_settlement_wins_once(setup_harness):
    service,ctx,factory,_=await ledger(setup_harness)
    await reserve(service,ctx,"a");assert await service.claim(**ctx,attempt_id="a")
    values=await asyncio.gather(*(PersistentBudgetService(factory).settle(**ctx,attempt_id="a",usage=Usage(n,0)) for n in (100,200)),return_exceptions=True)
    assert sum(isinstance(v,dict) for v in values)==1
    assert sum(isinstance(v,ValueError) for v in values)==1
    snap=await service.snapshot(**ctx)
    assert snap["committed_upper_bound_usd"]==D(1)
    assert snap["known_estimated_subtotal_usd"] in (D(".0001"),D(".0002"))
    assert not await service.claim(**ctx,attempt_id="a")

@pytest.mark.asyncio
async def test_independent_unknown_cache_bill_never_released(setup_harness):
    service,ctx,factory,_=await ledger(setup_harness)
    await reserve(service,ctx,"a");await service.claim(**ctx,attempt_id="a")
    with pytest.raises(ValueError,match="missing applicable cache rate"):
        await service.settle(**ctx,attempt_id="a",usage=Usage(100,0,cache_read_input_tokens=1))
    snap=await PersistentBudgetService(factory).snapshot(**ctx)
    assert snap["estimated_total_usd"] is None and snap["actual_billed_usd"] is None
    assert snap["unknown_held_usd"]==D(1)
    assert not await service.claim(**ctx,attempt_id="a")
    with pytest.raises(ValueError):await reserve(service,ctx,"b")

@pytest.mark.asyncio
async def test_independent_hostile_decimal_context_exact_db_cap(setup_harness):
    with localcontext() as local:
        local.prec=2
        service,ctx,_,_=await ledger(setup_harness)
        await reserve(service,ctx,"a",".51")
        with pytest.raises(ValueError):await reserve(service,ctx,"b",".50")
        assert (await service.snapshot(**ctx))["committed_upper_bound_usd"]==D(".51")

@pytest.mark.asyncio
async def test_independent_cancel_preserves_accounting_but_disables_dispatch(setup_harness):
    service,ctx,factory,start=await ledger(setup_harness)
    await reserve(service,ctx,"a");await service.claim(**ctx,attempt_id="a")
    async with factory() as db, db.begin():
        row=await db.get(ImportSession,start["session_id"]);row.status="CANCELLED"
    await service.mark_unknown(**ctx,attempt_id="a")
    await service.settle(**ctx,attempt_id="a",usage=Usage(100,20))
    snap=await service.snapshot(**ctx)
    assert snap["known_estimated_subtotal_usd"]==D(".00014")
    assert snap["committed_upper_bound_usd"]==D(1)
    with pytest.raises(ValueError):await service.claim(**ctx,attempt_id="a")

@pytest.mark.asyncio
@pytest.mark.parametrize("change",["model","rate","provider","source","authorization","org"])
async def test_independent_binding_changes_cannot_read_or_dispatch(setup_harness,change):
    service,ctx,_,_=await ledger(setup_harness)
    await reserve(service,ctx,"a")
    bad=deepcopy(ctx)
    if change=="model":bad["binding"]["rate"]["model"]="different"
    elif change=="rate":bad["binding"]["rate"]["input_usd_per_million"]="0"
    elif change=="provider":bad["binding"]["provider"]="different"
    elif change=="source":bad["binding"]["source_sha256"]="b"*64
    elif change=="authorization":bad["binding"]["authorization_id"]="different"
    else:bad["organization_id"]=uuid4()
    with pytest.raises(ValueError):await service.snapshot(**bad)
    with pytest.raises(ValueError):await service.claim(**bad,attempt_id="a")
    assert await service.claim(**ctx,attempt_id="a")
