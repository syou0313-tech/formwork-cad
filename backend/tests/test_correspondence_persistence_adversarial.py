"""Independent adversarial review: synthetic files and isolated database only.

No fixture uses production drawings, AI providers, or public service processes.
The parent owns the disposable database integration runner.
"""
from copy import deepcopy
from dataclasses import replace
import hashlib
import os
from pathlib import Path
from uuid import uuid4

import pytest


def _source_case(tmp_path, *, contents=(b"synthetic-source-A", b"synthetic-source-B")):
    from src.services.linked_source_snapshot import (
        LinkedSourceRecord, LinkedSourceSnapshotVerifier,
    )
    root = tmp_path / "uploads"
    project = str(uuid4())
    directory = root / "drawings" / project
    directory.mkdir(parents=True)
    records, manifest = [], []
    for content in contents:
        document = str(uuid4())
        path = directory / (document + ".pdf")
        path.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        records.append(LinkedSourceRecord(
            document_id=document, project_id=project, path=str(path),
            content_sha256=digest, size_bytes=len(content), page_count=2,
        ))
        manifest.append({
            "document_id": document, "source_sha256": digest, "page_count": 2,
            "revision_id": "common-release-1", "scope_id": "building-A",
        })
    return LinkedSourceSnapshotVerifier(upload_root=str(root)), records, manifest, root


def _source_error():
    from src.services.linked_source_snapshot import LinkedSourceSnapshotError
    return LinkedSourceSnapshotError


@pytest.mark.parametrize("index", [0, 1])
def test_independent_recheck_hashes_every_linked_file_even_when_size_mtime_restored(tmp_path, index):
    verifier, records, manifest, _ = _source_case(tmp_path)
    snapshot = verifier.capture_sync(records, manifest)
    path = Path(records[index].path)
    before = path.stat()
    path.write_bytes(b"X" * before.st_size)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(_source_error()):
        verifier.recheck_sync(snapshot, records, manifest)


@pytest.mark.parametrize("index", [0, 1])
def test_independent_identical_bytes_replacement_is_not_same_snapshot(tmp_path, index):
    verifier, records, manifest, _ = _source_case(tmp_path)
    snapshot = verifier.capture_sync(records, manifest)
    path = Path(records[index].path)
    replacement = path.with_suffix(".replacement")
    replacement.write_bytes(path.read_bytes())
    os.replace(replacement, path)
    with pytest.raises(_source_error()):
        verifier.recheck_sync(snapshot, records, manifest)


def test_independent_database_path_change_requires_fresh_snapshot(tmp_path):
    verifier, records, manifest, _ = _source_case(tmp_path)
    snapshot = verifier.capture_sync(records, manifest)
    alternate = Path(records[0].path).with_suffix(".alternate")
    alternate.write_bytes(Path(records[0].path).read_bytes())
    records[0] = replace(records[0], path=str(alternate))
    with pytest.raises(_source_error()):
        verifier.recheck_sync(snapshot, records, manifest)


@pytest.mark.parametrize("placement", ["sibling_prefix", "parent_traversal", "outside"])
def test_independent_path_boundary_is_not_string_prefix_or_normalized_traversal(tmp_path, placement):
    verifier, records, manifest, root = _source_case(tmp_path)
    original = Path(records[0].path)
    if placement == "sibling_prefix":
        target = tmp_path / "uploads-other" / original.name
        target.parent.mkdir()
        target.write_bytes(original.read_bytes())
        path = str(target)
    elif placement == "parent_traversal":
        path = str(root / ".." / "uploads" / original.relative_to(root))
    else:
        target = tmp_path / original.name
        target.write_bytes(original.read_bytes())
        path = str(target)
    records[0] = replace(records[0], path=path)
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)


@pytest.mark.parametrize("placement", ["leaf", "parent", "root"])
def test_independent_symlink_to_legitimate_identical_source_still_rejected(tmp_path, placement):
    verifier, records, manifest, root = _source_case(tmp_path)
    original = Path(records[0].path)
    if placement == "leaf":
        alias = original.with_suffix(".alias")
        alias.symlink_to(original)
        records[0] = replace(records[0], path=str(alias))
    elif placement == "parent":
        alias = root / "alias"
        alias.symlink_to(original.parent, target_is_directory=True)
        records[0] = replace(records[0], path=str(alias / original.name))
    else:
        from src.services.linked_source_snapshot import LinkedSourceSnapshotVerifier
        alias = tmp_path / "upload-alias"
        alias.symlink_to(root, target_is_directory=True)
        verifier = LinkedSourceSnapshotVerifier(upload_root=str(alias))
        records = [replace(r, path=str(alias / Path(r.path).relative_to(root))) for r in records]
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)


def test_independent_hard_link_alias_outside_root_is_rejected(tmp_path):
    verifier, records, manifest, _ = _source_case(tmp_path)
    os.link(records[0].path, tmp_path / "external-alias.pdf")
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)


def test_independent_fifo_is_rejected_without_waiting_for_writer(tmp_path):
    verifier, records, manifest, _ = _source_case(tmp_path)
    fifo = Path(records[0].path).with_suffix(".fifo")
    os.mkfifo(fifo)
    records[0] = replace(records[0], path=str(fifo))
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)


def test_independent_aggregate_limit_cannot_be_avoided_by_individually_small_sources(tmp_path):
    from src.services.linked_source_snapshot import LinkedSourceLimits, LinkedSourceSnapshotVerifier
    _, records, manifest, root = _source_case(tmp_path, contents=(b"A" * 16, b"B" * 16))
    verifier = LinkedSourceSnapshotVerifier(upload_root=str(root), limits=LinkedSourceLimits(
        max_file_bytes=32, max_total_bytes=31,
    ))
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)


@pytest.mark.parametrize("field,value", [
    ("page_count", 3), ("source_sha256", "c" * 64),
])
def test_independent_live_record_manifest_disagreement_fails_closed(tmp_path, field, value):
    verifier, records, manifest, _ = _source_case(tmp_path)
    manifest[1][field] = value
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)


@pytest.mark.parametrize("action", ["unlink", "replace_leaf", "replace_parent", "mutate_bytes"])
def test_independent_path_and_bytes_race_during_hash_never_passes(tmp_path, monkeypatch, action):
    from src.services import linked_source_snapshot as module
    verifier, records, manifest, _ = _source_case(tmp_path, contents=(b"A" * 256,))
    target = Path(records[0].path)
    original_read = module.os.read
    changed = False

    def raced_read(fd, amount):
        nonlocal changed
        data = original_read(fd, amount)
        if data and not changed:
            changed = True
            if action == "unlink":
                target.unlink()
            elif action == "replace_leaf":
                alternate = target.with_suffix(".new")
                alternate.write_bytes(data)
                os.replace(alternate, target)
            elif action == "replace_parent":
                old_parent = target.parent.with_name("moved-" + target.parent.name)
                target.parent.rename(old_parent)
                target.parent.mkdir()
                target.write_bytes(data)
            else:
                before = target.stat()
                target.write_bytes(b"Z" * before.st_size)
                os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        return data

    monkeypatch.setattr(module.os, "read", raced_read)
    with pytest.raises(_source_error()):
        verifier.capture_sync(records, manifest)
    assert changed, "The race must execute during the source read, not fail earlier."


def test_independent_snapshot_dict_is_detached_from_immutable_recheck_identity(tmp_path):
    verifier, records, manifest, _ = _source_case(tmp_path)
    snapshot = verifier.capture_sync(records, manifest)
    saved = deepcopy(snapshot.to_dict())
    exported = snapshot.to_dict()
    exported.clear()
    assert snapshot.to_dict() == saved
    assert verifier.recheck_sync(snapshot, records, manifest).to_dict() == saved


# Persistent tests deliberately build independent synthetic ORM and file fixtures.
import asyncio
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from src.db.models import Drawing, Floor, ImportCandidate, ImportSession, Member, Project
from src.services.import_harness_contract import STAGES, HarnessContractError
from src.services.import_harness_service import ImportHarnessService, HarnessStateError


@pytest_asyncio.fixture
async def independent_persistent_case(async_db_session, test_organization, test_user, tmp_path):
    from src.services.drawing_correspondence_harness import DrawingCorrespondenceHarnessService
    from test_drawing_correspondence import fixture

    verifier, records, manifest, root = _source_case(tmp_path)
    project_id = records[0].project_id
    from uuid import UUID
    project = Project(id=UUID(project_id), organization_id=test_organization.id,
                      created_by=test_user.id, name="Independent synthetic correspondence")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    async_db_session.add(project)
    await async_db_session.flush()
    drawings = [Drawing(
        id=UUID(record.document_id), project_id=project.id, filename=Path(record.path).name,
        mime="application/pdf", size_bytes=record.size_bytes, page_count=record.page_count,
        path=record.path, content_sha256=record.content_sha256,
    ) for record in records]
    async_db_session.add_all([floor, *drawings])
    await async_db_session.commit()
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    versions = {stage: {"prompt": "test-prompt-v1", "handler": "test-handler-v1",
                       "validator": "test-validator-v1", "schema": "test-schema-v1"}
                for stage in STAGES}
    harness = ImportHarnessService(factory,
        validators={stage: lambda value: [] for stage in STAGES},
        execution_versions=versions)
    ctx = {"session_id": uuid4(), "organization_id": test_organization.id,
           "actor_id": test_user.id}
    start = dict(ctx, project_id=project.id, floor_id=floor.id,
                 drawing_id=drawings[0].id, source_sha256=records[0].content_sha256,
                 page=1, prompt_versions={stage: "test-prompt-v1" for stage in STAGES},
                 schema_version="test-schema-v1", units={stage: ["main"] for stage in STAGES})
    await harness.start(**start)
    last_claim = None
    for stage in ("prepare", "schedule", "plan", "match"):
        claim = await harness.claim(**ctx, stage=stage, unit_id="main", material_input={"stage": stage})
        payload = {"checked": True}
        if stage == "match":
            payload["candidates"] = [{"type": "FND", "name": "F2", "width": .8, "depth": 1.6}]
        artifact = {"version": 1, "input_fingerprint": claim["input_fingerprint"],
                    "payload": payload, "unresolved": []}
        last = await harness.complete(**ctx, stage=stage, unit_id="main", token=claim["token"],
                                      generation=claim["generation"], artifact=artifact)
        last_claim = claim
    request = fixture()
    replacements = {
        "schedule": records[0].document_id, "plan": records[1].document_id,
        "a" * 64: records[0].content_sha256, "b" * 64: records[1].content_sha256,
    }
    def remap(value):
        if isinstance(value, dict):
            return {key: remap(item) for key, item in value.items()}
        if isinstance(value, list):
            return [remap(item) for item in value]
        return replacements.get(value, value) if isinstance(value, str) else value
    request = remap(request)
    service = DrawingCorrespondenceHarnessService(harness, verifier=verifier)
    return {"service": service, "harness": harness, "ctx": ctx, "factory": factory,
            "request": request, "version": last["version"], "records": records,
            "root": root, "start": start, "last_claim": last_claim, "last_artifact": artifact}


async def _persist(case):
    return await case["service"].persist(**case["ctx"], expected_version=case["version"],
                                         request=case["request"])


async def _metadata(case):
    async with case["factory"]() as db:
        row = await db.get(ImportSession, case["ctx"]["session_id"])
        return deepcopy(row.extraction_metadata), row.version


def _assert_invalidated(view):
    assert view["checkpoint_status"] == "INVALIDATED"
    assert view["snapshot_valid"] is False
    assert view["payload"] is None
    assert view["requires_review"] is True
    assert view["confirmation"] == "unconfirmed"


@pytest.mark.asyncio
async def test_persistent_independent_concurrent_exact_retry_has_one_checkpoint(independent_persistent_case):
    case = independent_persistent_case
    results = await asyncio.gather(_persist(case), _persist(case))
    assert results[0] == results[1]
    assert results[0]["snapshot_valid"] is True
    assert results[0]["payload"]["authority"] == "proposal_only"
    assert results[0]["payload"]["confirmation"] == "unconfirmed"
    async with case["factory"]() as db:
        assert (await db.execute(select(func.count()).select_from(ImportCandidate))).scalar_one() == 1
        assert (await db.execute(select(func.count()).select_from(Member))).scalar_one() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["revision_id", "scope_id"])
async def test_persistent_independent_revision_scope_change_requires_new_session(independent_persistent_case, field):
    case = independent_persistent_case
    saved = await _persist(case)
    changed = deepcopy(case["request"])
    changed["source_manifest"][1][field] = "new-common-context"
    before = await _metadata(case)
    view = await case["service"].revalidate(**case["ctx"], expected_version=saved["version"], request=changed)
    _assert_invalidated(view)
    after = await _metadata(case)
    assert after[0]["correspondence"]["content"]["request"] == before[0]["correspondence"]["content"]["request"]


@pytest.mark.asyncio
@pytest.mark.parametrize("index", [0, 1])
async def test_persistent_independent_real_bytes_change_latches_invalidation(independent_persistent_case, index):
    case = independent_persistent_case
    saved = await _persist(case)
    path = Path(case["records"][index].path)
    original = path.read_bytes()
    path.write_bytes(b"X" * len(original))
    invalid = await case["service"].inspect(**case["ctx"])
    _assert_invalidated(invalid)
    path.write_bytes(original)
    again = await case["service"].inspect(**case["ctx"])
    _assert_invalidated(again)
    assert again["version"] == invalid["version"]
    assert invalid["version"] > saved["version"]


@pytest.mark.asyncio
@pytest.mark.parametrize("column,value", [
    ("name", "human-name"), ("member_type", "COL"), ("height", 7.0),
    ("column_role", "STOREY_COLUMN"), ("pos_z", 9.0),
])
async def test_persistent_independent_separate_candidate_columns_are_not_invisible(
        independent_persistent_case, column, value):
    case = independent_persistent_case
    await _persist(case)
    async with case["factory"]() as db, db.begin():
        candidate = (await db.execute(select(ImportCandidate))).scalar_one()
        setattr(candidate, column, value)
    view = await case["service"].inspect(**case["ctx"])
    _assert_invalidated(view)
    async with case["factory"]() as db:
        candidate = (await db.execute(select(ImportCandidate))).scalar_one()
        assert getattr(candidate, column) == value


@pytest.mark.asyncio
@pytest.mark.parametrize("column,value", [
    ("name", "human-name"), ("member_type", "COL"), ("height", 7.0),
])
async def test_persistent_independent_first_binding_rejects_existing_candidate_drift(
        independent_persistent_case, column, value):
    case = independent_persistent_case
    async with case["factory"]() as db, db.begin():
        candidate = (await db.execute(select(ImportCandidate))).scalar_one()
        setattr(candidate, column, value)
    with pytest.raises(HarnessStateError):
        await _persist(case)
    metadata, _ = await _metadata(case)
    assert "correspondence" not in metadata


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["inspect", "claim", "complete", "retry", "resume", "start"])
async def test_persistent_independent_generic_harness_cannot_bypass_linked_source_guard(
        independent_persistent_case, operation):
    case = independent_persistent_case
    saved = await _persist(case)
    harness, ctx = case["harness"], case["ctx"]
    with pytest.raises(HarnessStateError):
        if operation == "inspect":
            await harness.inspect(**ctx)
        elif operation == "claim":
            await harness.claim(**ctx, stage="faces", unit_id="main", material_input={})
        elif operation == "complete":
            await harness.complete(**ctx, stage="match", unit_id="main",
                token=case["last_claim"]["token"], generation=case["last_claim"]["generation"],
                artifact=case["last_artifact"])
        elif operation == "retry":
            await harness.retry_unit(**ctx, stage="match", unit_id="main", handler=None)
        elif operation == "start":
            await harness.start(**case["start"])
        else:
            await harness.control(**ctx, expected_version=saved["version"], action="resume")


@pytest.mark.asyncio
async def test_persistent_independent_wrong_actor_cannot_invalidate_or_read(independent_persistent_case):
    case = independent_persistent_case
    await _persist(case)
    Path(case["records"][1].path).write_bytes(b"changed bytes")
    before = await _metadata(case)
    with pytest.raises(HarnessStateError):
        await case["service"].inspect(**{**case["ctx"], "actor_id": uuid4()})
    assert await _metadata(case) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["COMMITTING", "APPLIED", "READY"])
async def test_persistent_independent_adoption_status_drift_never_returns_current_payload(
        independent_persistent_case, status):
    case = independent_persistent_case
    await _persist(case)
    async with case["factory"]() as db, db.begin():
        row = await db.get(ImportSession, case["ctx"]["session_id"])
        row.status = status
    view = await case["service"].inspect(**case["ctx"])
    _assert_invalidated(view)
    assert view["status"] == status
    async with case["factory"]() as db:
        assert (await db.get(ImportSession, case["ctx"]["session_id"])).status == status


@pytest.mark.asyncio
@pytest.mark.parametrize("expected", [True, 0, -1, "9", None])
async def test_persistent_independent_version_input_is_not_coerced(independent_persistent_case, expected):
    case = independent_persistent_case
    before = await _metadata(case)
    with pytest.raises((HarnessStateError, HarnessContractError)):
        await case["service"].persist(**case["ctx"], expected_version=expected, request=case["request"])
    assert await _metadata(case) == before


@pytest.mark.asyncio
async def test_persistent_independent_binding_race_rechecks_guard_after_project_lock(
        independent_persistent_case, monkeypatch):
    case = independent_persistent_case
    entered, proceed = asyncio.Event(), asyncio.Event()
    original_scope = case["harness"]._scope

    async def delayed_scope(*args, **kwargs):
        if asyncio.current_task().get_name() == "independent-legacy-claim-race":
            entered.set()
            await proceed.wait()
        return await original_scope(*args, **kwargs)

    monkeypatch.setattr(case["harness"], "_scope", delayed_scope)
    task = asyncio.create_task(case["harness"].claim(
        **case["ctx"], stage="faces", unit_id="main", material_input={}),
        name="independent-legacy-claim-race")
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        await _persist(case)
    finally:
        proceed.set()
    with pytest.raises(HarnessStateError, match="GUARDED_ACCESS"):
        await asyncio.wait_for(task, timeout=10)
    metadata, _ = await _metadata(case)
    assert metadata["harness"]["units"]["faces:main"]["status"] == "PENDING"


@pytest.mark.asyncio
async def test_persistent_independent_invalidation_response_matches_saved_control_state(independent_persistent_case):
    case = independent_persistent_case
    saved = await _persist(case)
    Path(case["records"][1].path).write_bytes(b"changed source")
    view = await case["service"].inspect(**case["ctx"])
    _assert_invalidated(view)
    metadata, version = await _metadata(case)
    assert view["generation"] == metadata["harness"]["generation"] > saved["generation"]
    assert view["paused"] is metadata["harness"]["paused"] is True
    assert view["version"] == version


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["pause", "cancel"])
async def test_persistent_independent_stopped_session_has_no_reusable_payload(independent_persistent_case, action):
    case = independent_persistent_case
    saved = await _persist(case)
    stopped = await case["service"].control(**case["ctx"], expected_version=saved["version"], action=action)
    assert stopped["payload"] is None
    assert stopped["snapshot_valid"] is False
    inspected = await case["service"].inspect(**case["ctx"])
    assert inspected["payload"] is None
    assert inspected["snapshot_valid"] is False
    assert inspected["generation"] == stopped["generation"]
    with pytest.raises(HarnessStateError):
        await case["service"].persist(**case["ctx"], expected_version=stopped["version"], request=case["request"])


@pytest.mark.asyncio
async def test_persistent_independent_resume_checks_secondary_bytes_before_unpausing(independent_persistent_case):
    case = independent_persistent_case
    saved = await _persist(case)
    paused = await case["service"].control(**case["ctx"], expected_version=saved["version"], action="pause")
    Path(case["records"][1].path).write_bytes(b"changed source")
    result = await case["service"].control(**case["ctx"], expected_version=paused["version"], action="resume")
    _assert_invalidated(result)
    assert result["paused"] is True


def _independent_bridge_case():
    from src.services.correspondence_observation_bridge import legacy_observation_digest
    from src.services.reading_contract import reading_observation
    from test_drawing_correspondence import fixture, fact
    request = fixture()
    target = request["member_types"][0]
    target["cross_section"]["thickness_mm"] = fact()
    target["cross_section"]["diameter_mm"] = fact()
    target["section_axes"]["width_axis"]["value"] = "local_width"
    target["section_axes"]["depth_axis"]["value"] = "local_depth"
    readings = [{
        "field": name, "numeric_value": value, "unit": "m", "axis": axis,
        "basis": "design", "source_text": str(value), "bbox_2d": [.1, .1, .2, .2],
        "source_scope": "current_view", "reference_text": None,
    } for name, value, axis in [("width", .8, "local_width"), ("depth", 1.6, "local_depth")]]
    raw = reading_observation(
        {"type": "FND", "name": "F2", "width": .8, "depth": 1.6,
         "bbox_2d": [.1, .1, .3, .3], "input_evidence": {"field_readings": readings}},
        drawing_id=target["source"]["document_id"], page=target["source"]["page"],
        content_sha256=target["source"]["source_sha256"], source_format="pdf", extraction_mode="single",
    )
    return {"observations": [raw], "mappings": [{
        "input_index": 0, "input_digest": legacy_observation_digest(raw),
        "role": "member_types", "observation": target,
    }], "source_manifest": request["source_manifest"], "trusted_evidence": request["trusted_evidence"]}


def _refresh_bridge(data):
    from src.services.correspondence_observation_bridge import legacy_observation_digest
    for mapping in data["mappings"]:
        mapping["input_digest"] = legacy_observation_digest(data["observations"][mapping["input_index"]])


@pytest.mark.parametrize("kind", ["column", "beam", "unknown", "other"])
def test_bridge_independent_mapping_cannot_reclassify_foundation(kind):
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    data["mappings"][0]["observation"]["member_kind"] = kind
    result = assess_legacy_observations(**data)
    assert result["transform_ready"] is False
    assert result["correspondence_request"] is None
    assert result["original_inputs"] == data


@pytest.mark.parametrize("axis", ["local_depth", "X", "unknown", None])
def test_bridge_independent_candidate_axis_cannot_disagree_with_saved_field_axis(axis):
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    data["observations"][0]["fields"]["width"]["candidates"][0]["axis"] = axis
    _refresh_bridge(data)
    result = assess_legacy_observations(**data)
    assert result["transform_ready"] is False
    assert result["correspondence_request"] is None


@pytest.mark.parametrize("damage", ["missing_source", "changed_hash", "missing_scope", "unknown_bbox"])
def test_bridge_independent_mapping_never_repairs_unverifiable_original(damage):
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    raw = data["observations"][0]
    if damage == "missing_source":
        del raw["source"]
    elif damage == "changed_hash":
        raw["source"]["content_sha256"] = "c" * 64
    elif damage == "missing_scope":
        data["mappings"][0]["observation"]["scope"].update(state="unknown", value=None)
    else:
        raw["raw_tile_provenance"] = {"tile_id": 1}
        raw["source"]["bbox_space"] = "unknown"
    _refresh_bridge(data)
    result = assess_legacy_observations(**data)
    assert result["transform_ready"] is False
    assert result["correspondence_request"] is None
    assert result["original_inputs"] == data


@pytest.mark.parametrize("boxes", [
    ([.1, .1, .4, .4], [.2, .2, .5, .5]),
    ([.1, .1, .4, .4], [.4, .1, .7, .4]),
])
def test_bridge_independent_tile_overlap_and_touch_never_force_merge(boxes):
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    data["observations"].append(deepcopy(data["observations"][0]))
    data["mappings"].append(deepcopy(data["mappings"][0]))
    data["mappings"][1]["input_index"] = 1
    data["mappings"][1]["observation"]["id"] = "second-independent-observation"
    data["mappings"][1]["observation"]["entity_id"] = "second-independent-entity"
    for index, (raw, box) in enumerate(zip(data["observations"], boxes)):
        raw["source"]["bbox_2d"] = box
        raw["tile_provenance"] = {"tile_id": 1 if index == 0 else "1"}
    _refresh_bridge(data)
    result = assess_legacy_observations(**data)
    assert result["correspondence_request"] is None
    assert len(result["assessments"]) == 2
    assert result["original_inputs"] == data
    assert all("tile_physical_identity_unproven" in row["unresolved_reasons"]
               for row in result["assessments"])
    assert result["confirmation"] == "unconfirmed" and result["requires_review"] is True


def test_bridge_independent_positive_baseline_is_lossless_unconfirmed():
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    original = deepcopy(data)
    result = assess_legacy_observations(**data)
    assert result["transform_ready"] is True
    assert len(result["correspondence_request"]["member_types"]) == 1
    assert result["original_inputs"] == original and data == original
    assert result["confirmation"] == "unconfirmed"
    assert result["authority"] == "proposal_only" and result["requires_review"] is True


@pytest.mark.parametrize("section,field", [
    ("cross_section", "width_mm"), ("cross_section", "depth_mm"),
    ("cross_section", "thickness_mm"), ("cross_section", "diameter_mm"),
    ("section_axes", "width_axis"), ("section_axes", "depth_axis"),
])
def test_bridge_independent_not_applicable_does_not_hide_legacy_input(section, field):
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    data["mappings"][0]["observation"][section][field] = {
        "state": "not_applicable", "value": None,
        "evidence_ids": ["ev-type"], "alternatives": [],
    }
    result = assess_legacy_observations(**data)
    assert result["transform_ready"] is False
    assert result["correspondence_request"] is None
    assert result["original_inputs"] == data


@pytest.mark.parametrize("field", ["width_mm", "depth_mm"])
def test_bridge_independent_conflict_projection_cannot_replace_candidate_dimensions(field):
    from src.services.correspondence_observation_bridge import assess_legacy_observations
    data = _independent_bridge_case()
    data["mappings"][0]["observation"]["cross_section"][field] = {
        "state": "conflict", "value": None, "evidence_ids": ["ev-type"],
        "alternatives": [{"value": value, "evidence_ids": ["ev-type"]} for value in (800, 1600)],
    }
    result = assess_legacy_observations(**data)
    assert result["transform_ready"] is False
    assert result["correspondence_request"] is None
