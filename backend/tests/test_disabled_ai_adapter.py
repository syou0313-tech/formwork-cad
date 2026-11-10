"""Fixed synthetic only; DB tests run in the parent's disposable internal runner."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.db.models import Drawing, Floor, ImportSession, Project, SyntheticDispatchApproval
from src.services.disabled_ai_adapter import (
    DisabledAIAdapter, PreparedDisabledFixture, prepare_disabled_fixture, dispatch_real,
)
from src.services.local_trial_contract import (
    FIXTURE_SOURCES, FIXTURE_IMAGES, fixed_fixture_contract, prepare_local_trial_contract,
    SOURCE_SPECS, ROI_SPECS,
)
from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
from src.services.import_harness_contract import STAGES
from src.services.import_harness_service import ImportHarnessService
from src.services.linked_source_snapshot import LinkedSourceSnapshotVerifier

CALL = "large_foundation-0:extract"
NEXT_CALL = "large_foundation-0:independent_reread"


def contract():
    now = datetime.now(timezone.utc)
    return fixed_fixture_contract(created_at=now-timedelta(minutes=1), expires_at=now+timedelta(hours=1))


def prepare(manifest=None, **kwargs):
    manifest = manifest or [dict(document_id=str(uuid4()), source_sha256=hashlib.sha256(b).hexdigest(),
        page_count=1, revision_id="synthetic-r1", scope_id="synthetic-s1") for b in FIXTURE_SOURCES]
    return prepare_disabled_fixture(contract=kwargs.pop("contract", contract()), source_manifest=manifest,
        organization_id=kwargs.pop("organization_id", uuid4()), actor_id=kwargs.pop("actor_id", uuid4()), **kwargs)


def test_immutable_snapshot_includes_contract_scope_and_fixed_bytes():
    prepared = prepare()
    assert prepared.source_snapshots == FIXTURE_SOURCES and prepared.image_snapshots == FIXTURE_IMAGES
    assert json.loads(prepared.canonical_body)["contract_sha256"] == prepared.contract.digest
    with pytest.raises(AttributeError): prepared.canonical_body = b"changed"


@pytest.mark.parametrize("field", ["source", "image", "body", "contract"])
def test_modified_snapshot_is_rejected(field):
    prepared = prepare()
    if field == "source": prepared = replace(prepared, source_snapshots=(b"customer", FIXTURE_SOURCES[1]))
    elif field == "image": prepared = replace(prepared, image_snapshots=(b"real PNG",)*4)
    elif field == "body": prepared = replace(prepared, canonical_body=prepared.canonical_body.replace(b'"planned_calls":12', b'"planned_calls":13'))
    else: prepared = replace(prepared, contract=replace(prepared.contract, canonical_body=prepared.contract.canonical_body+b" "))
    with pytest.raises(ValueError): DisabledAIAdapter(None, correspondence=None, prepared=prepared)


@pytest.mark.parametrize("field,value", [("page_count",2), ("page_count",True), ("source_sha256","f"*64), ("scope_id",""), ("revision_id",None)])
def test_source_manifest_mismatch_rejected(field,value):
    p = prepare(); manifest=json.loads(p.canonical_body)["source_manifest"]; manifest[0][field]=value
    with pytest.raises(ValueError): prepare(manifest)


def test_real_contract_always_rejected_before_db_access():
    now=datetime.now(timezone.utc)
    real=prepare_local_trial_contract(source_refs={x[0]:"/not-read/source-"+str(i) for i,x in enumerate(SOURCE_SPECS)},
        roi_refs={x[0]:"/not-read/roi-"+str(i) for i,x in enumerate(ROI_SPECS)}, created_at=now)
    with pytest.raises(ValueError, match="live_dispatch_blocked"):
        dispatch_real(contract=real,now=now)
    with pytest.raises(ValueError, match="FIXED_SYNTHETIC_ONLY"):
        prepare(contract=real)
    with pytest.raises(ValueError, match="live_dispatch_blocked"):
        dispatch_real(contract=contract(),now=now)


@pytest_asyncio.fixture
async def disabled_env(async_db_session, test_organization, test_user, tmp_path):
    from test_drawing_correspondence import fixture
    from test_import_harness_service import through_match
    request=fixture(); root=tmp_path/"fixed-disabled-sources"; root.mkdir()
    project=Project(id=uuid4(),organization_id=test_organization.id,created_by=test_user.id,name="Fixed disabled adapter")
    floor=Floor(id=uuid4(),project_id=project.id,name="1F",elevation=0.)
    ids,hashes,paths,drawings={},{},[],[]
    for index,item in enumerate(request["source_manifest"]):
        body=FIXTURE_SOURCES[index]; path=root/f"source-{index}.pdf"; path.write_bytes(body); paths.append(path)
        ids[item["document_id"]]=str(uuid4()); hashes[item["source_sha256"]]=hashlib.sha256(body).hexdigest()
        drawings.append(Drawing(id=UUID(ids[item["document_id"]]),project_id=project.id,filename=path.name,
            path=str(path),mime="application/pdf",content_sha256=hashes[item["source_sha256"]],page_count=1,size_bytes=len(body)))
    def remap(value):
        if type(value) is dict:
            return {key: ids[item] if key=="document_id" else hashes[item] if key=="source_sha256"
                    else 1 if key in {"page","page_count"} else remap(item) for key,item in value.items()}
        if type(value) is list: return [remap(item) for item in value]
        return value
    request=remap(request)
    async_db_session.add(project); await async_db_session.flush()
    async_db_session.add_all([floor,*drawings]); await async_db_session.commit()
    factory=async_sessionmaker(async_db_session.bind,expire_on_commit=False)
    versions={stage:dict(prompt="p1",handler="h1",validator="v1",schema="s1") for stage in STAGES}
    harness=ImportHarnessService(factory,validators={stage:lambda p: [] if p.get("checked") else ["unchecked"] for stage in STAGES},execution_versions=versions)
    start=dict(session_id=uuid4(),organization_id=test_organization.id,project_id=project.id,floor_id=floor.id,
        drawing_id=drawings[0].id,actor_id=test_user.id,source_sha256=drawings[0].content_sha256,page=1,
        prompt_versions={stage:"p1" for stage in STAGES},schema_version="s1",units={stage:["main"] for stage in STAGES})
    await harness.start(**start)
    ctx={k:start[k] for k in ("session_id","organization_id","actor_id")}
    _,view=await through_match(harness,ctx)
    correspondence=DrawingCorrespondenceHarnessService(harness,verifier=LinkedSourceSnapshotVerifier(upload_root=root))
    view=await correspondence.persist(**ctx,expected_version=view["version"],request=request)
    prepared=prepare(request["source_manifest"],organization_id=test_organization.id,actor_id=test_user.id)
    adapter=DisabledAIAdapter(factory,correspondence=correspondence,prepared=prepared)
    budget_context=await adapter.create_fixture_budget(budget_id=uuid4(),session_id=ctx["session_id"],authorization_id="disabled-fixture-"+uuid4().hex)
    async with factory() as db:
        row=await db.get(ImportSession,ctx["session_id"])
        digest=row.extraction_metadata["correspondence"]["content_digest"]
        now=await db.scalar(select(func.clock_timestamp()))
    approval=dict(**budget_context,expected_generation=view["generation"],expected_correspondence_digest=digest,
        expected_dispatch_contract_digest=prepared.digest,expires_at=now+timedelta(hours=1),evidence="synthetic-fixture-explicit")
    return dict(adapter=adapter,service=adapter,ctx=budget_context,budget_context=budget_context,approval=approval,
        factory=factory,correspondence=correspondence,prepared=prepared,paths=paths,source_ctx=ctx,request=request,view=view)


async def replay(e,call_id=CALL,**kwargs):
    return await e["adapter"].replay_fixture(budget_context=e["ctx"],call_id=call_id,**kwargs)


@pytest.mark.asyncio
async def test_replay_binds_contract_and_committed_payload_with_no_real_result(disabled_env):
    e=disabled_env; await e["adapter"].create_fixture_approval(**e["approval"])
    result=await replay(e)
    assert result["mock_calls"]==1 and result["provider_calls"]==0
    assert result["real_method_status"]=="not_run" and not result["real_authorization"]
    assert result["actual_billed_usd"] is None and not result["adoption_permitted"]
    snapshot=await e["adapter"].snapshot(**e["ctx"])
    assert snapshot["attempts"][0]["payload_sha256"]==result["payload_digest"]
    assert snapshot["committed_upper_bound_usd"]==1
    again=await replay(e,outcome="timeout")
    assert not again["claimed"] and again["mock_calls"]==0
    assert (await e["adapter"].snapshot(**e["ctx"]))["committed_upper_bound_usd"]==1


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome",["429","529","timeout","commit_unknown"])
async def test_unknown_stops_entire_run_across_adapter_restart(disabled_env,outcome):
    e=disabled_env; await e["adapter"].create_fixture_approval(**e["approval"])
    result=await replay(e,outcome=outcome)
    assert result["mock_calls"]==int(outcome!="commit_unknown")
    restarted=DisabledAIAdapter(e["factory"],correspondence=e["correspondence"],prepared=e["prepared"])
    for call in [CALL,NEXT_CALL]:
        with pytest.raises(ValueError,match="UNRESOLVED_ATTEMPT"):
            await restarted.replay_fixture(budget_context=e["ctx"],call_id=call)
    snapshot=await restarted.snapshot(**e["ctx"])
    assert snapshot["unknown_held_usd"]==1 and snapshot["estimated_total_usd"] is None
    assert len(snapshot["attempts"])==1


@pytest.mark.asyncio
@pytest.mark.parametrize("change",["missing","bytes","revoked","expiry","contract","wrong_org","scope"])
async def test_change_before_reservation_blocks_without_spending(disabled_env,change):
    e=disabled_env
    if change!="missing": await e["adapter"].create_fixture_approval(**e["approval"])
    if change=="bytes": e["paths"][1].write_bytes(b"changed fixed source")
    elif change=="revoked": await e["adapter"].revoke_fixture_approval(authorization_id=e["ctx"]["binding"]["authorization_id"],organization_id=e["ctx"]["organization_id"])
    elif change=="expiry":
        async with e["factory"]() as db,db.begin():
            approval=await db.get(SyntheticDispatchApproval,e["ctx"]["binding"]["authorization_id"])
            approval.expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
    elif change=="contract":
        p=e["prepared"]; e["adapter"]._prepared=replace(p,canonical_body=p.canonical_body+b" ")
    elif change=="wrong_org":
        with pytest.raises(ValueError): await e["adapter"].replay_fixture(budget_context={**e["ctx"],"organization_id":uuid4()},call_id=CALL)
        return
    elif change=="scope":
        request=deepcopy(e["request"]); request["source_manifest"][1]["scope_id"]="changed"
        await e["correspondence"].revalidate(**e["source_ctx"],expected_version=e["view"]["version"],request=request)
    with pytest.raises(ValueError): await replay(e)
    if change=="contract": e["adapter"]._prepared=e["prepared"]
    assert (await e["adapter"].snapshot(**e["ctx"]))["attempts"]==[]


@pytest.mark.asyncio
@pytest.mark.parametrize("change",["bytes","revoke","cancel"])
async def test_second_gate_after_committed_claim_never_records_stale_input(disabled_env,monkeypatch,change):
    e=disabled_env; await e["adapter"].create_fixture_approval(**e["approval"])
    original=e["adapter"]._service.claim
    async def changed_claim(**kwargs):
        claimed=await original(**kwargs)
        if change=="bytes": e["paths"][0].write_bytes(b"post claim replacement")
        elif change=="revoke":
            await e["adapter"].revoke_fixture_approval(authorization_id=e["ctx"]["binding"]["authorization_id"],organization_id=e["ctx"]["organization_id"])
        else: raise asyncio.CancelledError()
        return claimed
    monkeypatch.setattr(e["adapter"]._service,"claim",changed_claim)
    records=[]
    monkeypatch.setattr("src.services.disabled_ai_adapter.fixed_http_record",lambda **kw:records.append(kw))
    with pytest.raises((ValueError,asyncio.CancelledError)): await replay(e)
    assert records==[]
    snapshot=await e["adapter"].snapshot(**e["ctx"])
    assert snapshot["unknown_held_usd"]==1 and snapshot["attempts"][0]["state"]=="claimed"


@pytest.mark.asyncio
async def test_multiple_instances_cannot_record_same_call_twice(disabled_env):
    e=disabled_env; await e["adapter"].create_fixture_approval(**e["approval"])
    adapters=[DisabledAIAdapter(e["factory"],correspondence=e["correspondence"],prepared=e["prepared"]) for _ in range(4)]
    results=await asyncio.wait_for(asyncio.gather(*(a.replay_fixture(budget_context=e["ctx"],call_id=CALL) for a in adapters),return_exceptions=True),timeout=15)
    assert sum(r["mock_calls"] for r in results if isinstance(r,dict))==1
    snapshot=await e["adapter"].snapshot(**e["ctx"])
    assert len(snapshot["attempts"])==1 and snapshot["committed_upper_bound_usd"]==1


@pytest.mark.asyncio
async def test_exact_twelve_calls_no_extra_or_automatic_retry(disabled_env):
    e=disabled_env; await e["adapter"].create_fixture_approval(**e["approval"])
    for call in json.loads(e["prepared"].contract.canonical_body)["calls"]:
        assert (await replay(e,call_id=call["call_id"]))["mock_calls"]==1
    for bad in ["arbitrary",CALL+":retry",True]:
        with pytest.raises(ValueError,match="FIXED_CALL_REQUIRED"): await replay(e,call_id=bad)
    snapshot=await e["adapter"].snapshot(**e["ctx"])
    assert len(snapshot["attempts"])==12 and snapshot["committed_upper_bound_usd"]==12
    assert snapshot["actual_billed_usd"] is None
