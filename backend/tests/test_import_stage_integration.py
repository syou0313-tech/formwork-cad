"""Real transaction tests, exclusively for the disposable isolated test DB.

No model provider, original drawing read, API/Celery invocation or Member write.
"""
from copy import deepcopy
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.db.models import Drawing, Floor, ImportCandidate, ImportSession, Member, Project
from src.services.import_harness_contract import STAGES, HarnessContractError, canonical_digest
from src.services.import_harness_service import HarnessStateError, ImportHarnessService
from src.services.import_stage_adapter import ImportStageAdapter
from test_import_stage_adapter import SOURCE, fact, fixtures


@pytest_asyncio.fixture
async def staged(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), organization_id=test_organization.id, created_by=test_user.id, name="Stage synthetic")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="synthetic-stages.pdf", mime="application/pdf",
                      size_bytes=10, page_count=2, path="/never-read/synthetic-stages.pdf", content_sha256=SOURCE)
    async_db_session.add(project)
    await async_db_session.flush()
    async_db_session.add_all([floor, drawing])
    await async_db_session.commit()
    outputs, materials = fixtures()
    calls = []
    async def model(request):
        stage = request["stage"]
        calls.append(stage)
        return deepcopy(outputs[stage])
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    adapter = ImportStageAdapter(factory, model_callable=model)
    start = dict(session_id=uuid4(), organization_id=test_organization.id, project_id=project.id,
        floor_id=floor.id, drawing_id=drawing.id, actor_id=test_user.id, source_sha256=SOURCE, page=1,
        units={stage: ["main"] for stage in STAGES})
    ctx = {key: start[key] for key in ("session_id", "organization_id", "actor_id")}
    await adapter.start(**start)
    return adapter, outputs, materials, ctx, start, factory, calls


async def run(staged, stage):
    adapter, outputs, materials, ctx, _, _, _ = staged
    material = materials.get(stage, {"source_sha256": SOURCE, "evidence": [], "observations": []})
    return await adapter.execute_unit(**ctx, stage=stage, unit_id="main", material_input=material)


async def through_match(staged):
    result = None
    for stage in ("prepare", "schedule", "plan", "match"):
        result = await run(staged, stage)
    return result


@pytest.mark.asyncio
async def test_internal_adapter_persists_only_review_candidates_then_stops_at_faces(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    result = await through_match(staged)
    assert result["units"]["match:main"]["status"] == "COMPLETED"
    async with factory() as db:
        candidates = (await db.execute(select(ImportCandidate))).scalars().all()
        assert len(candidates) == 1 and candidates[0].requires_review
        assert candidates[0].reviewed_by is None and not candidates[0].human_corrected
        assert candidates[0].original_payload == outputs["match"]["candidates"][0]
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one() == 0
    result = await run(staged, "faces")
    assert result["units"]["faces:main"]["status"] == "REVIEW_REQUIRED"
    assert "E_STAGE_DEFERRED" in result["units"]["faces:main"]["validation_issues"]
    assert result["units"]["calculate:main"]["status"] == "PENDING"
    assert result["status"] != "REVIEW_READY" and calls == ["prepare", "schedule", "plan", "match"]
    with pytest.raises(HarnessStateError, match="DEPENDENCY_INCOMPLETE"):
        await run(staged, "calculate")


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["unknown", "conflict"])
async def test_unresolved_reading_persisted_without_candidates_or_zero_fill(staged, state):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    unknown = fact(None, ["schedule-source"], state=state, alternatives=(
        [{"value": 800, "evidence_ids": ["schedule-source"]}, {"value": 900, "evidence_ids": ["schedule-source"]}] if state == "conflict" else []))
    outputs["schedule"]["member_types"][0]["cross_section"]["width_mm"] = deepcopy(unknown)
    next(row for row in materials["schedule"]["observations"] if row["field"] == "cross_section.width_mm")["fact"] = deepcopy(unknown)
    await run(staged, "prepare")
    result = await run(staged, "schedule")
    unit = result["units"]["schedule:main"]
    assert unit["status"] == "REVIEW_REQUIRED"
    assert unit["artifact"]["payload"]["member_types"][0]["cross_section"]["width_mm"] == unknown
    with pytest.raises(HarnessStateError, match="DEPENDENCY_INCOMPLETE"):
        await run(staged, "match")
    async with factory() as db:
        assert (await db.execute(select(func.count()).select_from(ImportCandidate))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one() == 0


@pytest.mark.asyncio
async def test_direct_complete_cannot_bypass_persisted_source_context(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    claim = await adapter.harness.claim(**ctx, stage="prepare", unit_id="main", material_input=materials["prepare"])
    forged = deepcopy(outputs["prepare"])
    forged["evidence"][0]["text_quote"] = "fabricated schedule"
    with pytest.raises(HarnessContractError, match="ungrounded_evidence"):
        await adapter.harness.complete(**ctx, stage="prepare", unit_id="main", token=claim["token"], generation=claim["generation"],
            artifact={"version": 1, "input_fingerprint": claim["input_fingerprint"], "payload": forged, "unresolved": []})
    assert (await adapter.harness.inspect(**ctx))["units"]["prepare:main"]["status"] == "RUNNING"
    assert calls == []


@pytest.mark.asyncio
async def test_direct_complete_derives_review_even_when_caller_omits_it(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    materials["prepare"]["observations"] = []
    claim = await adapter.harness.claim(**ctx, stage="prepare", unit_id="main", material_input=materials["prepare"])
    result = await adapter.harness.complete(**ctx, stage="prepare", unit_id="main", token=claim["token"], generation=claim["generation"],
        artifact={"version": 1, "input_fingerprint": claim["input_fingerprint"], "payload": outputs["prepare"], "unresolved": []})
    assert result["units"]["prepare:main"]["status"] == "REVIEW_REQUIRED"
    assert "unverified_source_fact" in result["units"]["prepare:main"]["validation_issues"]


@pytest.mark.asyncio
async def test_restart_cannot_omit_context_registry_silently(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    unsafe = ImportHarnessService(factory, validators=adapter.harness.validators, execution_versions=adapter.harness.execution_versions)
    with pytest.raises(HarnessStateError, match="CONTEXT_VALIDATION_CHANGED"):
        await unsafe.claim(**ctx, stage="prepare", unit_id="main", material_input=materials["prepare"])


@pytest.mark.asyncio
async def test_restart_reuses_valid_checkpoint_without_reinvoking_model(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    await run(staged, "prepare")
    async def must_not_call(_): raise AssertionError("cached result should not call model")
    resumed = ImportStageAdapter(factory, model_callable=must_not_call)
    result = await resumed.execute_unit(**ctx, stage="prepare", unit_id="main", material_input=materials["prepare"])
    assert result["cached"] is True and calls == ["prepare"]


@pytest.mark.asyncio
@pytest.mark.parametrize("next_stage", ["prepare", "schedule"])
async def test_self_consistent_forged_checkpoint_digest_cannot_skip_grounding(staged, next_stage):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    await run(staged, "prepare")
    async with factory() as db, db.begin():
        row = await db.get(ImportSession, start["session_id"])
        metadata = deepcopy(row.extraction_metadata)
        unit = metadata["harness"]["units"]["prepare:main"]
        unit["artifact"]["payload"]["evidence"][0]["text_quote"] = "invented schedule"
        unit["output_digest"] = canonical_digest(unit["artifact"], kind="output")
        row.extraction_metadata = metadata
    with pytest.raises(HarnessContractError, match="ungrounded_evidence"):
        await run(staged, next_stage)
    assert calls == ["prepare"]


@pytest.mark.asyncio
async def test_human_correction_remains_fenced_on_cached_and_later_stage(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    await through_match(staged)
    async with factory() as db, db.begin():
        candidate = (await db.execute(select(ImportCandidate))).scalar_one()
        corrected = deepcopy(candidate.candidate_payload)
        corrected["name"] = "human name"
        candidate.candidate_payload = corrected
        candidate.human_corrected = True
        candidate.reviewed_by = ctx["actor_id"]
    for stage in ("match", "faces"):
        with pytest.raises(HarnessStateError, match="HUMAN_REVIEW_CHANGED"):
            await run(staged, stage)
    async with factory() as db:
        candidate = (await db.execute(select(ImportCandidate))).scalar_one()
        assert candidate.candidate_payload["name"] == "human name" and candidate.human_corrected
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one() == 0


@pytest.mark.asyncio
async def test_approved_project_still_rejects_adapter_work(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    async with factory() as db, db.begin():
        (await db.get(Project, start["project_id"])).settings = {"status": "approved"}
    with pytest.raises(HarnessStateError, match="PROJECT_APPROVED"):
        await run(staged, "prepare")
    assert calls == []


@pytest.mark.asyncio
async def test_model_failure_records_only_safe_error_then_retry_uses_saved_input(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    async def failing(_): raise RuntimeError("not persisted private diagnostic")
    broken = ImportStageAdapter(factory, model_callable=failing)
    with pytest.raises(RuntimeError):
        await broken.execute_unit(**ctx, stage="prepare", unit_id="main", material_input=materials["prepare"])
    view = await adapter.harness.inspect(**ctx)
    assert view["units"]["prepare:main"]["error_code"] == "E_STAGE_HANDLER"
    assert "private diagnostic" not in str(view)
    result = await adapter.retry_unit(**ctx, stage="prepare", unit_id="main")
    assert result["units"]["prepare:main"]["status"] == "COMPLETED"
    assert result["units"]["prepare:main"]["attempts"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["unknown", "conflict"])
async def test_conservative_model_disagreement_is_saved_not_failed(staged, state):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    unresolved = fact(None, ["schedule-source"], state=state, alternatives=(
        [{"value": 800, "evidence_ids": ["schedule-source"]}, {"value": 900, "evidence_ids": ["schedule-source"]}]
        if state == "conflict" else []))
    outputs["schedule"]["member_types"][0]["cross_section"]["width_mm"] = unresolved
    await run(staged, "prepare")
    result = await run(staged, "schedule")
    unit = result["units"]["schedule:main"]
    assert unit["status"] == "REVIEW_REQUIRED"
    assert "source_fact_disagreement" in unit["validation_issues"]
    assert unit["artifact"]["payload"]["member_types"][0]["cross_section"]["width_mm"] == unresolved
    original = next(row for row in unit["material_input"]["observations"] if row["field"] == "cross_section.width_mm")
    assert original["fact"]["value"] == 800


@pytest.mark.asyncio
async def test_direct_complete_enforces_actual_source_page_count(staged):
    adapter, outputs, materials, ctx, start, factory, calls = staged
    materials["prepare"]["evidence"][0]["page"] = 999
    outputs["prepare"]["evidence"][0]["page"] = 999
    outputs["prepare"]["pages"][0]["page"] = 999
    claim = await adapter.harness.claim(**ctx, stage="prepare", unit_id="main", material_input=materials["prepare"])
    with pytest.raises(HarnessContractError, match="invalid_source_evidence"):
        await adapter.harness.complete(**ctx, stage="prepare", unit_id="main", token=claim["token"], generation=claim["generation"],
            artifact={"version": 1, "input_fingerprint": claim["input_fingerprint"], "payload": outputs["prepare"], "unresolved": []})
    assert (await adapter.harness.inspect(**ctx))["units"]["prepare:main"]["status"] == "RUNNING"


@pytest.mark.parametrize("registry", [{}, {"prepare": lambda *_: []}, [], {stage: None for stage in STAGES}])
def test_explicit_invalid_context_registry_fails_closed(registry):
    from src.services.import_stage_prompts import EXECUTION_VERSIONS
    with pytest.raises(HarnessStateError, match="CONTEXT_VALIDATORS_REQUIRED"):
        ImportHarnessService(None, validators={stage: lambda _: [] for stage in STAGES},
                             context_validators=registry, execution_versions=EXECUTION_VERSIONS)
