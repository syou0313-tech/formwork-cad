"""Preview integration against the parent's isolated synthetic PostGIS runner."""
from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from src.db.models import ImportCandidate, ImportSession, Member
from src.services import geometry_quantity_bridge as bridge
from src.services.geometry_quantity_preview import GeometryQuantityPreviewService
from src.services.import_harness_contract import HarnessContractError
from src.services.import_harness_service import HarnessStateError

from test_drawing_correspondence_harness import persistent_correspondence, persist
from test_geometry_quantity_bridge import fixture


def geometry_for(env):
    # Dimensions are the independently supplied .8 x 1.6 x .45 synthetic fixture,
    # never copied from the phase-four result. Only source/entity bindings vary.
    _, geometry = fixture()
    request = env["request"]
    source_instance = request["instances"][0]
    identity = source_instance["id"]
    row = geometry["members"][0]
    row["instance_observation_id"] = identity
    geometry["inventory"]["instance_observation_ids"] = [identity]
    for key in ("floor", "revision", "scope"):
        row[key]["value"] = source_instance[key]["value"]
    geometry["trusted_evidence"][0].update(source_instance["source"])
    geometry["correspondence_digest"] = bridge.geometry_input_digest(request)
    return geometry


async def snapshot(env):
    async with env["factory"]() as db:
        session = await db.get(ImportSession, env["start"]["session_id"])
        candidates = (await db.execute(select(ImportCandidate).where(
            ImportCandidate.session_id == session.id).order_by(ImportCandidate.ordinal))).scalars().all()
        return {
            "version": session.version, "status": session.status,
            "metadata": deepcopy(session.extraction_metadata),
            "candidates": [(str(row.id), row.version, row.human_corrected, row.requires_review,
                            deepcopy(row.original_payload), deepcopy(row.candidate_payload)) for row in candidates],
            "member_count": (await db.execute(select(func.count()).select_from(Member))).scalar_one(),
        }


@pytest.mark.asyncio
async def test_preview_checks_checkpoint_and_preserves_all_persistent_quantities(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    service = GeometryQuantityPreviewService(env["service"])
    before = await snapshot(env)
    result = await service.preview(**env["ctx"], expected_version=view["version"], validated_geometry=geometry_for(env))
    assert result["status"] == "ready_for_review"
    assert result["source_check"] == "verified_before_and_after_preview"
    assert result["preview"]["totals"] == {"formwork_area_m2": 2.16, "concrete_volume_m3": .576}
    assert result["adoption_permitted"] is False
    assert await snapshot(env) == before
    assert result == await service.preview(
        **env["ctx"], expected_version=view["version"], validated_geometry=geometry_for(env))


@pytest.mark.asyncio
async def test_checkpoint_match_alone_never_provides_geometry(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    result = await GeometryQuantityPreviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"])
    assert result["status"] == "unresolved"
    assert result["preview"]["members"][0]["quantities"] is None
    assert result["preview"]["totals"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["organization_id", "actor_id", "session_id"])
async def test_preview_preserves_existing_authorization(persistent_correspondence, field):
    env = persistent_correspondence
    view = await persist(env)
    context = {**env["ctx"], field: uuid4()}
    with pytest.raises(HarnessStateError):
        await GeometryQuantityPreviewService(env["service"]).preview(
            **context, expected_version=view["version"], validated_geometry=geometry_for(env))


@pytest.mark.asyncio
async def test_stale_version_and_wrong_independent_binding_rejected(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    service = GeometryQuantityPreviewService(env["service"])
    with pytest.raises(HarnessStateError, match="VERSION_CONFLICT"):
        await service.preview(**env["ctx"], expected_version=view["version"]+1,
                              validated_geometry=geometry_for(env))
    geometry = geometry_for(env)
    geometry["correspondence_digest"] = "0"*64
    with pytest.raises(HarnessContractError, match="stale_correspondence_binding"):
        await service.preview(**env["ctx"], expected_version=view["version"], validated_geometry=geometry)


@pytest.mark.asyncio
async def test_original_changed_before_preview_exposes_no_quantity(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    env["paths"][1].write_bytes(b"changed synthetic source before preview")
    result = await GeometryQuantityPreviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], validated_geometry=geometry_for(env))
    assert result["status"] == "unresolved" and result["preview"] is None
    assert result["checkpoint_status"] == "INVALIDATED"


@pytest.mark.asyncio
async def test_original_changed_during_calculation_discards_all_quantities(persistent_correspondence, monkeypatch):
    env = persistent_correspondence
    view = await persist(env)
    original = bridge._calculate

    def mutate_source(*args):
        result = original(*args)
        env["paths"][1].write_bytes(b"changed synthetic source during isolated calculation")
        return result

    monkeypatch.setattr(bridge, "_calculate", mutate_source)
    result = await GeometryQuantityPreviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], validated_geometry=geometry_for(env))
    assert result["preview"] is None
    assert result["unresolved_reasons"] == ["correspondence_changed_during_quantity_preview"]
    assert result["checkpoint_status"] == "INVALIDATED"
    after = await snapshot(env)
    assert after["member_count"] == 0
    assert after["metadata"]["harness"]["paused"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["pause", "human_candidate", "parent_status"])
async def test_interleaved_changes_never_return_old_preview(persistent_correspondence, monkeypatch, change):
    env = persistent_correspondence
    view = await persist(env)
    original_inspect = env["service"].inspect
    count = 0

    async def interleaved(**context):
        nonlocal count
        count += 1
        if count == 2:
            if change == "pause":
                await env["service"].control(**context, expected_version=view["version"], action="pause")
            else:
                async with env["factory"]() as db, db.begin():
                    if change == "human_candidate":
                        candidate = (await db.execute(select(ImportCandidate).where(
                            ImportCandidate.session_id == env["start"]["session_id"]))).scalars().one()
                        candidate.version += 1
                        candidate.human_corrected = True
                    else:
                        row = await db.get(ImportSession, env["start"]["session_id"])
                        row.status = "APPLIED"
        return await original_inspect(**context)

    monkeypatch.setattr(env["service"], "inspect", interleaved)
    result = await GeometryQuantityPreviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], validated_geometry=geometry_for(env))
    assert count == 2
    assert result["preview"] is None
    assert result["status"] == "unresolved"


@pytest.mark.asyncio
async def test_paused_preview_no_payload_then_resume_rechecks(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    paused = await env["service"].control(**env["ctx"], expected_version=view["version"], action="pause")
    service = GeometryQuantityPreviewService(env["service"])
    assert (await service.preview(**env["ctx"], expected_version=paused["version"],
                                  validated_geometry=geometry_for(env)))["preview"] is None
    resumed = await env["service"].control(**env["ctx"], expected_version=paused["version"], action="resume")
    assert (await service.preview(**env["ctx"], expected_version=resumed["version"],
                                  validated_geometry=geometry_for(env)))["status"] == "ready_for_review"


def test_no_fake_service_can_skip_source_and_authorization_guards():
    with pytest.raises(HarnessStateError, match="GUARDED_CORRESPONDENCE_SERVICE_REQUIRED"):
        GeometryQuantityPreviewService(object())

