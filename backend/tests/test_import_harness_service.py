"""Transactional harness tests: synthetic DB only; no AI, file or network reads."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import async_sessionmaker
from src.db.models import Drawing, Floor, ImportCandidate, ImportSession, Member, Project
from src.services.import_harness_contract import STAGES, Limits, HarnessContractError
from src.services.import_harness_service import ImportHarnessService, HarnessStateError


@pytest_asyncio.fixture
async def setup_harness(async_db_session, test_organization, test_user):
    project=Project(id=uuid4(),organization_id=test_organization.id,created_by=test_user.id,name="Harness synthetic")
    floor=Floor(id=uuid4(),project_id=project.id,name="1F",elevation=0.)
    drawing=Drawing(id=uuid4(),project_id=project.id,filename="synthetic.pdf",mime="application/pdf",
        size_bytes=10,page_count=3,path="/never-read/synthetic.pdf",content_sha256="a"*64)
    async_db_session.add(project);await async_db_session.flush()
    async_db_session.add_all([floor,drawing]);await async_db_session.commit()
    factory=async_sessionmaker(async_db_session.bind,expire_on_commit=False)
    validators={stage:(lambda p: [] if p.get("checked") is True else ["independent_check_required"]) for stage in STAGES}
    versions={stage:{"prompt":"prompt-v1","handler":"handler-v1","validator":"validator-v1","schema":"reading-v2"} for stage in STAGES}
    service=ImportHarnessService(factory,validators=validators,execution_versions=versions)
    start=dict(session_id=uuid4(),organization_id=test_organization.id,project_id=project.id,
        floor_id=floor.id,drawing_id=drawing.id,actor_id=test_user.id,source_sha256="a"*64,page=1,
        prompt_versions={stage:"prompt-v1" for stage in STAGES},schema_version="reading-v2",
        units={stage:["main"] for stage in STAGES})
    ctx={key:start[key] for key in ("session_id","organization_id","actor_id")}
    await service.start(**start)
    return service,start,ctx,factory


def output(claim,stage,**changes):
    payload={"checked":True,"stage":stage}
    if stage=="match":payload["candidates"]=[{"type":"FND","name":"F2","width":.8,"depth":1.6,"height":None}]
    return {"version":1,"input_fingerprint":claim["input_fingerprint"],"payload":payload,"unresolved":[],**changes}


async def finish(service,ctx,stage,**changes):
    claim=await service.claim(**ctx,stage=stage,unit_id="main",material_input={"scope":stage})
    result=await service.complete(**ctx,stage=stage,unit_id="main",token=claim["token"],
        generation=claim["generation"],artifact=output(claim,stage,**changes))
    return claim,result


async def through_match(service,ctx):
    for stage in ("prepare","schedule","plan"):
        await finish(service,ctx,stage)
    return await finish(service,ctx,"match")


@pytest.mark.asyncio
async def test_full_pipeline_stops_at_human_review_and_never_writes_members(setup_harness):
    service,start,ctx,factory=setup_harness
    for stage in STAGES:
        _,result=await finish(service,ctx,stage)
    assert result["status"]=="REVIEW_READY"
    async with factory() as db:
        rows=(await db.execute(select(ImportCandidate))).scalars().all()
        assert len(rows)==1 and rows[0].requires_review and not rows[0].human_corrected
        assert rows[0].reviewed_by is None and rows[0].candidate_payload["height"] is None
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one()==0


@pytest.mark.asyncio
async def test_same_start_uuid_idempotent_and_changed_manifest_rejected(setup_harness):
    service,start,ctx,factory=setup_harness
    one,two=await asyncio.gather(service.start(**start),service.start(**start))
    assert one==two
    changed={**start,"mode":"replace"}
    with pytest.raises(HarnessStateError,match="START_CONFLICT"):await service.start(**changed)
    async with factory() as db:
        assert (await db.execute(select(func.count()).select_from(ImportSession))).scalar_one()==1


@pytest.mark.asyncio
async def test_concurrent_claim_has_one_winner(setup_harness):
    service,start,ctx,factory=setup_harness
    args=dict(**ctx,stage="prepare",unit_id="main",material_input={})
    results=await asyncio.gather(service.claim(**args),service.claim(**args),return_exceptions=True)
    assert sum(isinstance(x,dict) for x in results)==1
    assert sum(isinstance(x,HarnessStateError) for x in results)==1
    assert (await service.inspect(**ctx))["total_attempts"]==1


@pytest.mark.asyncio
async def test_dependency_order_and_parallel_completion_versions(setup_harness):
    service,start,ctx,factory=setup_harness
    with pytest.raises(HarnessStateError,match="DEPENDENCY_INCOMPLETE"):
        await service.claim(**ctx,stage="match",unit_id="main",material_input={})
    await finish(service,ctx,"prepare")
    claims=await asyncio.gather(*[service.claim(**ctx,stage=stage,unit_id="main",material_input={}) for stage in ("schedule","plan")])
    for stage,claim in reversed(list(zip(("schedule","plan"),claims))):
        await service.complete(**ctx,stage=stage,unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,stage))
    claim=await service.claim(**ctx,stage="match",unit_id="main",material_input={})
    assert set(claim["input"]["dependencies"])=={"schedule:main","plan:main"}


@pytest.mark.asyncio
async def test_unresolved_or_validator_failure_blocks_successors(setup_harness):
    service,start,ctx,factory=setup_harness
    _,result=await finish(service,ctx,"prepare",unresolved=["page role unknown"])
    assert result["units"]["prepare:main"]["status"]=="REVIEW_REQUIRED"
    with pytest.raises(HarnessStateError,match="DEPENDENCY_INCOMPLETE"):
        await service.claim(**ctx,stage="plan",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_schema_valid_output_is_not_semantically_complete(setup_harness):
    service,start,ctx,factory=setup_harness
    _,result=await finish(service,ctx,"prepare",payload={"checked":False})
    assert result["units"]["prepare:main"]["validation_issues"]==["independent_check_required"]


@pytest.mark.asyncio
async def test_completion_idempotence_and_conflicting_replay(setup_harness):
    service,start,ctx,factory=setup_harness
    claim,result=await finish(service,ctx,"prepare")
    kwargs=dict(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"])
    assert (await service.complete(**kwargs,artifact=output(claim,"prepare")))["version"]==result["version"]
    with pytest.raises(HarnessStateError,match="COMPLETION_CONFLICT"):
        await service.complete(**kwargs,artifact=output(claim,"prepare",payload={"checked":True,"different":1}))
    cached=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={"scope":"prepare"})
    assert cached["cached"] is True


@pytest.mark.asyncio
async def test_changed_retry_input_requires_new_session(setup_harness):
    service,start,ctx,factory=setup_harness
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={"a":1})
    await service.fail(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"])
    with pytest.raises(HarnessStateError,match="INPUT_CHANGED"):
        await service.claim(**ctx,stage="prepare",unit_id="main",material_input={"a":2})


@pytest.mark.asyncio
async def test_pause_resume_invalidates_old_attempt_and_keeps_budget(setup_harness):
    service,start,ctx,factory=setup_harness
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    paused=await service.control(**ctx,expected_version=claim["version"],action="pause")
    with pytest.raises(HarnessStateError,match="SESSION_STOPPED"):
        await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"prepare"))
    await service.control(**ctx,expected_version=paused["version"],action="resume")
    newer=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    assert newer["token"]!=claim["token"]
    with pytest.raises(HarnessStateError,match="STALE_ATTEMPT"):
        await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"prepare"))
    assert (await service.inspect(**ctx))["total_attempts"]==2


@pytest.mark.asyncio
async def test_cancel_terminal_and_stale_control_rejected(setup_harness):
    service,start,ctx,factory=setup_harness
    view=await service.inspect(**ctx)
    await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    with pytest.raises(HarnessStateError,match="VERSION_CONFLICT"):
        await service.control(**ctx,expected_version=view["version"],action="pause")
    view=await service.inspect(**ctx)
    await service.control(**ctx,expected_version=view["version"],action="cancel")
    with pytest.raises(HarnessStateError,match="SESSION_STOPPED"):
        await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_expired_lease_requires_explicit_recovery_and_old_token_cannot_finish(setup_harness):
    service,start,ctx,factory=setup_harness
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    async with factory() as db,db.begin():
        row=await db.get(ImportSession,start["session_id"]);meta=deepcopy(row.extraction_metadata)
        meta["harness"]["units"]["prepare:main"]["lease_until"]=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
        row.extraction_metadata=meta
    with pytest.raises(HarnessStateError,match="LEASE_EXPIRED"):
        await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"prepare"))
    await service.recover_expired(**ctx,stage="prepare",unit_id="main",token=claim["token"])
    newer=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    with pytest.raises(HarnessStateError,match="STALE_ATTEMPT"):
        await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"prepare"))
    assert newer["token"]!=claim["token"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change",["hash","page_count","delete","approved"])
async def test_source_changes_and_approval_stop_completion(setup_harness,change):
    service,start,ctx,factory=setup_harness
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    async with factory() as db,db.begin():
        drawing=await db.get(Drawing,start["drawing_id"])
        if change=="hash":drawing.content_sha256="b"*64
        elif change=="page_count":drawing.page_count=4
        elif change=="delete":await db.delete(drawing)
        else:(await db.get(Project,start["project_id"])).settings={"status":"approved"}
    with pytest.raises(HarnessStateError):
        await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"prepare"))


@pytest.mark.asyncio
async def test_foreign_organization_cannot_claim_or_inspect(setup_harness):
    service,start,ctx,factory=setup_harness;bad={**ctx,"organization_id":uuid4()}
    with pytest.raises(HarnessStateError,match="NOT_FOUND"):await service.inspect(**bad)
    with pytest.raises(HarnessStateError,match="NOT_FOUND"):
        await service.claim(**bad,stage="prepare",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_partial_candidate_insert_rolls_back_and_human_flags_cannot_be_injected(setup_harness):
    service,start,ctx,factory=setup_harness
    for stage in ("prepare","schedule","plan"):await finish(service,ctx,stage)
    claim=await service.claim(**ctx,stage="match",unit_id="main",material_input={})
    artifact=output(claim,"match");artifact["payload"]["candidates"].append({"type":"FND","name":"bad","is_confirmed":True})
    with pytest.raises(HarnessStateError,match="INVALID_CANDIDATE"):
        await service.complete(**ctx,stage="match",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=artifact)
    async with factory() as db:
        assert (await db.execute(select(func.count()).select_from(ImportCandidate))).scalar_one()==0
    assert (await service.inspect(**ctx))["units"]["match:main"]["status"]=="RUNNING"


@pytest.mark.asyncio
async def test_replayed_completion_preserves_human_candidate_correction(setup_harness):
    service,start,ctx,factory=setup_harness
    claim,_=await through_match(service,ctx)
    async with factory() as db,db.begin():
        candidate=(await db.execute(select(ImportCandidate))).scalar_one()
        candidate.candidate_payload={"type":"FND","name":"human","width":1.2};candidate.human_corrected=True;candidate.reviewed_by=ctx["actor_id"]
    with pytest.raises(HarnessStateError,match="HUMAN_REVIEW_CHANGED"):
        await service.complete(**ctx,stage="match",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"match"))
    with pytest.raises(HarnessStateError,match="HUMAN_REVIEW_CHANGED"):
        await service.claim(**ctx,stage="faces",unit_id="main",material_input={})
    async with factory() as db:
        candidate=(await db.execute(select(ImportCandidate))).scalar_one()
        assert candidate.candidate_payload["width"]==1.2 and candidate.human_corrected


@pytest.mark.asyncio
async def test_attempt_limit_survives_pause_resume(setup_harness):
    service,start,ctx,factory=setup_harness
    for _ in range(service.limits.max_attempts):
        claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
        await service.fail(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"])
    view=await service.inspect(**ctx);paused=await service.control(**ctx,expected_version=view["version"],action="pause")
    await service.control(**ctx,expected_version=paused["version"],action="resume")
    with pytest.raises(HarnessStateError,match="ATTEMPT_BUDGET"):
        await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_oversized_input_rejected_before_handler_and_failed_output_not_success(setup_harness):
    service,start,ctx,factory=setup_harness
    called=[]
    async def handler(claim):called.append(True);return {"malformed":True}
    with pytest.raises(HarnessContractError):
        await service.execute_unit(**ctx,stage="prepare",unit_id="main",material_input={"huge":"x"*300000},handler=handler)
    assert not called
    with pytest.raises(HarnessContractError):
        await service.execute_unit(**ctx,stage="prepare",unit_id="main",material_input={},handler=handler)
    assert (await service.inspect(**ctx))["units"]["prepare:main"]["status"]=="FAILED"


@pytest.mark.asyncio
async def test_new_service_instance_resumes_persisted_results(setup_harness):
    service,start,ctx,factory=setup_harness
    await finish(service,ctx,"prepare")
    resumed=ImportHarnessService(factory,validators=service.validators,execution_versions=service.execution_versions)
    claim=await resumed.claim(**ctx,stage="schedule",unit_id="main",material_input={})
    assert claim["input"]["dependencies"]["prepare:main"]["payload"]["checked"] is True


@pytest.mark.asyncio
async def test_cached_corrupt_output_is_rejected(setup_harness):
    service,start,ctx,factory=setup_harness
    await finish(service,ctx,"prepare")
    async with factory() as db,db.begin():
        row=await db.get(ImportSession,start["session_id"]);meta=deepcopy(row.extraction_metadata)
        meta["harness"]["units"]["prepare:main"]["artifact"]["payload"]["checked"]=False
        row.extraction_metadata=meta
    with pytest.raises(HarnessStateError,match="CHECKPOINT_CORRUPT"):
        await service.claim(**ctx,stage="prepare",unit_id="main",material_input={"scope":"prepare"})


@pytest.mark.asyncio
@pytest.mark.parametrize("change",["hash","delete","approved","expired"])
async def test_authorized_stop_and_history_work_after_source_invalidates(setup_harness,change):
    service,start,ctx,factory=setup_harness
    await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    async with factory() as db,db.begin():
        if change=="hash":(await db.get(Drawing,start["drawing_id"])).content_sha256="b"*64
        elif change=="delete":await db.delete(await db.get(Drawing,start["drawing_id"]))
        elif change=="approved":(await db.get(Project,start["project_id"])).settings={"status":"approved"}
        else:(await db.get(ImportSession,start["session_id"])).expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
    view=await service.inspect(**ctx)
    stopped=await service.control(**ctx,expected_version=view["version"],action="cancel")
    assert stopped["status"]=="CANCELLED"


@pytest.mark.asyncio
async def test_source_row_is_locked_during_completion(setup_harness):
    service,start,ctx,factory=setup_harness
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})
    entered=asyncio.Event();release=asyncio.Event();changed=asyncio.Event()
    original=service._scope
    async def barrier(*args,**kwargs):
        result=await original(*args,**kwargs);entered.set();await release.wait();return result
    service._scope=barrier
    completing=asyncio.create_task(service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],
        generation=claim["generation"],artifact=output(claim,"prepare")))
    await asyncio.wait_for(entered.wait(),5)
    async def mutate():
        async with factory() as db,db.begin():
            (await db.get(Drawing,start["drawing_id"])).content_sha256="b"*64
        changed.set()
    mutation=asyncio.create_task(mutate())
    await asyncio.sleep(.05)
    assert not changed.is_set()
    release.set();await asyncio.wait_for(completing,5);await asyncio.wait_for(mutation,5)
    service._scope=original
    with pytest.raises(HarnessStateError,match="SOURCE_CHANGED"):
        await service.claim(**ctx,stage="schedule",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_manifest_modification_cannot_silently_change_prompt_plan(setup_harness):
    service,start,ctx,factory=setup_harness
    async with factory() as db,db.begin():
        row=await db.get(ImportSession,start["session_id"]);meta=deepcopy(row.extraction_metadata)
        meta["harness"]["manifest"]["prompt_versions"]["prepare"]="tampered"
        row.extraction_metadata=meta
    with pytest.raises(HarnessStateError,match="CHECKPOINT_CORRUPT"):
        await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_new_handler_or_validator_version_requires_new_session(setup_harness):
    service,start,ctx,factory=setup_harness
    versions=deepcopy(service.execution_versions);versions["prepare"]["validator"]="validator-v2"
    changed=ImportHarnessService(factory,validators=service.validators,execution_versions=versions)
    with pytest.raises(HarnessStateError,match="EXECUTION_VERSION_CHANGED"):
        await changed.claim(**ctx,stage="prepare",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_review_required_completion_is_idempotent(setup_harness):
    service,start,ctx,factory=setup_harness
    claim,result=await finish(service,ctx,"prepare",unresolved=["needs original drawing"])
    again=await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],
        generation=claim["generation"],artifact=output(claim,"prepare",unresolved=["needs original drawing"]))
    assert again["version"]==result["version"]


@pytest.mark.asyncio
async def test_restart_can_retry_saved_input_without_reconstructing_it(setup_harness):
    service,start,ctx,factory=setup_harness
    material={"page":1,"observations":[{"field":"width","value":None}]}
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input=material)
    await service.fail(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"])
    material["page"]=999
    resumed=ImportHarnessService(factory,validators=service.validators,execution_versions=service.execution_versions)
    async def handler(retry):
        assert retry["input"]["material"]["page"]==1
        assert retry["input"]["material"]["observations"][0]["value"] is None
        return output(retry,"prepare")
    result=await resumed.retry_unit(**ctx,stage="prepare",unit_id="main",handler=handler)
    assert result["units"]["prepare:main"]["status"]=="COMPLETED"
    assert result["total_attempts"]==2


@pytest.mark.asyncio
async def test_unit_stage_corruption_cannot_hide_dependency(setup_harness):
    service,start,ctx,factory=setup_harness
    async with factory() as db,db.begin():
        row=await db.get(ImportSession,start["session_id"]);meta=deepcopy(row.extraction_metadata)
        meta["harness"]["units"]["schedule:main"]["stage"]="prepare";row.extraction_metadata=meta
    with pytest.raises(HarnessStateError,match="CHECKPOINT_CORRUPT"):
        await service.claim(**ctx,stage="prepare",unit_id="main",material_input={})


@pytest.mark.asyncio
async def test_saved_material_change_is_rejected_before_completion(setup_harness):
    service,start,ctx,factory=setup_harness
    claim=await service.claim(**ctx,stage="prepare",unit_id="main",material_input={"a":1})
    async with factory() as db,db.begin():
        row=await db.get(ImportSession,start["session_id"]);meta=deepcopy(row.extraction_metadata)
        meta["harness"]["units"]["prepare:main"]["material_input"]={"a":2};row.extraction_metadata=meta
    with pytest.raises(HarnessStateError,match="CHECKPOINT_CORRUPT"):
        await service.complete(**ctx,stage="prepare",unit_id="main",token=claim["token"],generation=claim["generation"],artifact=output(claim,"prepare"))
