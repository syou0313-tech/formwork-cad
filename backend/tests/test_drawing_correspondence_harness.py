"""Synthetic persistent correspondence tests, for the parent's isolated DB runner."""
import asyncio
from copy import deepcopy
import hashlib
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.db.models import Drawing, Floor, ImportCandidate, ImportSession, Member, Project
from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
from src.services.import_harness_contract import STAGES
from src.services.import_harness_service import HarnessStateError, ImportHarnessService
from src.services.linked_source_snapshot import LinkedSourceSnapshotVerifier


@pytest_asyncio.fixture
async def persistent_correspondence(async_db_session, test_organization, test_user, tmp_path):
    from test_drawing_correspondence import fixture
    from test_import_harness_service import through_match
    request = fixture()
    root = tmp_path / "sources"
    root.mkdir()
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      created_by=test_user.id, name="Synthetic persisted correspondence")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    ids, hashes, paths, drawings = {}, {}, [], []
    for index, item in enumerate(request["source_manifest"]):
        body = f"synthetic correspondence source {index}\n".encode()
        path = root / f"source-{index}.pdf"
        path.write_bytes(body)
        paths.append(path)
        ids[item["document_id"]] = str(uuid4())
        hashes[item["source_sha256"]] = hashlib.sha256(body).hexdigest()
        drawings.append(Drawing(
            id=UUID(ids[item["document_id"]]), project_id=project.id,
            filename=path.name, path=str(path), mime="application/pdf",
            content_sha256=hashes[item["source_sha256"]], page_count=item["page_count"],
            size_bytes=len(body),
        ))
    def remap(value):
        if type(value) is dict:
            return {key: ids[item] if key == "document_id" else
                    hashes[item] if key == "source_sha256" else remap(item)
                    for key, item in value.items()}
        if type(value) is list:
            return [remap(item) for item in value]
        return value
    request = remap(request)
    async_db_session.add(project)
    await async_db_session.flush()
    async_db_session.add_all([floor, *drawings])
    await async_db_session.commit()
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    versions = {stage: dict(prompt="p1", handler="h1", validator="v1", schema="s1") for stage in STAGES}
    harness = ImportHarnessService(
        factory, validators={stage: lambda p: [] if p.get("checked") else ["unchecked"] for stage in STAGES},
        execution_versions=versions,
    )
    start = dict(
        session_id=uuid4(), organization_id=test_organization.id, project_id=project.id,
        floor_id=floor.id, drawing_id=drawings[0].id, actor_id=test_user.id,
        source_sha256=drawings[0].content_sha256, page=1,
        prompt_versions={stage: "p1" for stage in STAGES}, schema_version="s1",
        units={stage: ["main"] for stage in STAGES},
    )
    await harness.start(**start)
    ctx = {key: start[key] for key in ("session_id", "organization_id", "actor_id")}
    _, view = await through_match(harness, ctx)
    service = DrawingCorrespondenceHarnessService(
        harness, verifier=LinkedSourceSnapshotVerifier(upload_root=root))
    return dict(service=service, harness=harness, factory=factory, start=start, ctx=ctx,
                request=request, paths=paths, version=view["version"])


async def persist(env):
    return await env["service"].persist(
        **env["ctx"], expected_version=env["version"], request=env["request"])


@pytest.mark.asyncio
async def test_persisted_checkpoint_reuses_parent_and_preserves_unconfirmed_candidates(persistent_correspondence):
    env = persistent_correspondence
    async with env["factory"]() as db:
        original = deepcopy((await db.get(ImportSession, env["start"]["session_id"])).extraction_metadata["harness"])
    view = await persist(env)
    assert view["checkpoint_status"] == "UNCONFIRMED" and view["snapshot_valid"]
    assert view["payload"]["authority"] == "proposal_only"
    assert view["payload"]["confirmation"] == "unconfirmed"
    assert view["status"] == "PENDING"
    async with env["factory"]() as db:
        row = await db.get(ImportSession, env["start"]["session_id"])
        assert row.extraction_metadata["harness"] == original
        saved = row.extraction_metadata["correspondence"]
        assert saved["content"]["request"] == env["request"]
        assert saved["content"]["payload"] == view["payload"]
        assert saved["content"]["source_snapshot"]
        candidates = (await db.execute(select(ImportCandidate))).scalars().all()
        assert len(candidates) == 1 and candidates[0].version == 1
        assert candidates[0].requires_review and not candidates[0].human_corrected
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one() == 0
    restarted = DrawingCorrespondenceHarnessService(env["harness"], verifier=env["service"].verifier)
    assert await restarted.inspect(**env["ctx"]) == view


@pytest.mark.asyncio
async def test_same_request_concurrent_persist_is_idempotent(persistent_correspondence):
    env = persistent_correspondence
    first, second = await asyncio.gather(persist(env), persist(env))
    assert first == second
    assert first["version"] == env["version"] + 1
    assert await persist(env) == first


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["inspect", "claim", "complete", "fail", "recover", "control", "start", "retry"])
async def test_generic_entry_points_refuse_bound_sessions(persistent_correspondence, operation):
    env = persistent_correspondence
    view = await persist(env)
    harness, ctx = env["harness"], env["ctx"]
    unit = dict(**ctx, stage="faces", unit_id="main")
    with pytest.raises(HarnessStateError, match="LINKED_CHECKPOINT_REQUIRES_GUARDED_ACCESS"):
        if operation == "inspect":
            await harness.inspect(**ctx)
        elif operation == "claim":
            await harness.claim(**unit, material_input={})
        elif operation == "complete":
            await harness.complete(**unit, token="never", generation=1, artifact={})
        elif operation == "fail":
            await harness.fail(**unit, token="never", generation=1)
        elif operation == "recover":
            await harness.recover_expired(**unit, token="never")
        elif operation == "control":
            await harness.control(**ctx, expected_version=view["version"], action="pause")
        elif operation == "start":
            await harness.start(**env["start"])
        else:
            await harness.retry_unit(**unit, handler=lambda _claim: None)


@pytest.mark.asyncio
@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("change", ["bytes", "delete", "row_hash", "page_count"])
async def test_all_linked_changes_persist_terminal_invalidation(persistent_correspondence, index, change):
    env = persistent_correspondence
    before = await persist(env)
    if change == "bytes":
        env["paths"][index].write_bytes(b"changed synthetic source")
    elif change == "delete":
        env["paths"][index].unlink()
    else:
        async with env["factory"]() as db, db.begin():
            drawing = await db.get(Drawing, UUID(env["request"]["source_manifest"][index]["document_id"]))
            if change == "row_hash":
                drawing.content_sha256 = "9" * 64
            else:
                drawing.page_count += 1
    view = await env["service"].inspect(**env["ctx"])
    assert view["checkpoint_status"] == "INVALIDATED"
    assert not view["snapshot_valid"] and view["payload"] is None and view["paused"]
    assert view["generation"] == before["generation"] + 1
    assert view["status"] == "INCOMPLETE" and view["invalidation_reason"]
    async with env["factory"]() as db:
        row = await db.get(ImportSession, env["ctx"]["session_id"])
        assert row.extraction_metadata["correspondence"]["status"] == "INVALIDATED"
        assert row.extraction_metadata["correspondence"]["content"]["payload"] == before["payload"]
        assert row.extraction_metadata["harness"]["paused"] is True
        assert row.extraction_metadata["harness"]["generation"] == view["generation"]
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one() == 0
    assert await env["service"].inspect(**env["ctx"]) == view
    assert (await env["service"].control(
        **env["ctx"], expected_version=view["version"], action="resume"))["payload"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["revision_id", "scope_id"])
async def test_explicit_changed_applicability_requires_new_session(persistent_correspondence, field):
    env = persistent_correspondence
    before = await persist(env)
    request = deepcopy(env["request"])
    request["source_manifest"][1][field] = "changed-explicit-context"
    view = await env["service"].revalidate(
        **env["ctx"], expected_version=before["version"], request=request)
    assert view["checkpoint_status"] == "INVALIDATED" and view["payload"] is None
    assert view["invalidation_reason"] == "INPUT_CHANGED_NEW_SESSION_REQUIRED"


@pytest.mark.asyncio
async def test_pause_resume_checks_sources_and_never_exposes_paused_output(persistent_correspondence):
    env = persistent_correspondence
    before = await persist(env)
    paused = await env["service"].control(
        **env["ctx"], expected_version=before["version"], action="pause")
    assert paused["paused"] and not paused["snapshot_valid"] and paused["payload"] is None
    with pytest.raises(HarnessStateError, match="SESSION_STOPPED"):
        await env["service"].revalidate(
            **env["ctx"], expected_version=paused["version"], request=env["request"])
    resumed = await env["service"].control(
        **env["ctx"], expected_version=paused["version"], action="resume")
    assert resumed["snapshot_valid"] and not resumed["paused"]
    paused = await env["service"].control(
        **env["ctx"], expected_version=resumed["version"], action="pause")
    env["paths"][1].write_bytes(b"changed while paused")
    invalid = await env["service"].control(
        **env["ctx"], expected_version=paused["version"], action="resume")
    assert invalid["checkpoint_status"] == "INVALIDATED" and invalid["paused"]


@pytest.mark.asyncio
async def test_stale_version_and_foreign_org_cannot_change_checkpoint(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    with pytest.raises(HarnessStateError, match="VERSION_CONFLICT"):
        await env["service"].revalidate(
            **env["ctx"], expected_version=1, request=env["request"])
    ctx = {**env["ctx"], "organization_id": uuid4()}
    with pytest.raises(HarnessStateError, match="NOT_FOUND"):
        await env["service"].inspect(**ctx)
    assert await env["service"].inspect(**env["ctx"]) == view
