"""Guarded independent comparison with isolated synthetic DB/files only."""
from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import ImportCandidate, ImportSession
from src.services import independent_reading_review as review
from src.services.import_harness_contract import canonical_digest
from src.services.import_harness_service import HarnessStateError

from test_drawing_correspondence_harness import persistent_correspondence, persist
from test_geometry_quantity_integration import geometry_for, snapshot
from test_independent_reading_review import fixture


def review_for(env):
    _, packet = fixture()
    original_request, _ = fixture()
    documents = {old["document_id"]: new for old, new in
                 zip(original_request["source_manifest"], env["request"]["source_manifest"])}
    def remap(value):
        if type(value) is dict:
            result = {key: remap(item) for key, item in value.items()}
            if "document_id" in value:
                source = documents[value["document_id"]]
                result.update(document_id=source["document_id"], source_sha256=source["source_sha256"])
            return result
        if type(value) is list:
            return [remap(item) for item in value]
        return value
    packet = remap(packet)
    packet["correspondence_digest"] = canonical_digest(env["request"])
    return packet


@pytest.mark.asyncio
async def test_comparison_checks_source_before_after_and_writes_no_candidates_or_quantities(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    service = review.IndependentReadingReviewService(env["service"])
    before = await snapshot(env)
    result = await service.preview(**env["ctx"], expected_version=view["version"],
                                   independent_review=review_for(env))
    assert result["status"] == "unresolved"
    assert result["preview"]["summary"]["comparison_status"] == "matched"
    assert result["source_check"] == "verified_before_and_after_preview"
    assert result["independent_rereading_verified"] is result["adoption_permitted"] is False
    assert result["provenance_status"] == "synthetic_assertions"
    assert result == await service.preview(**env["ctx"], expected_version=view["version"],
                                          independent_review=review_for(env))
    assert await snapshot(env) == before


@pytest.mark.asyncio
async def test_compatible_optional_geometry_is_only_unconfirmed_proposal(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=review_for(env),
        validated_geometry=geometry_for(env))
    quantity = result["preview"]["quantity_preview"]
    assert quantity["totals"] == {"formwork_area_m2": 2.16, "concrete_volume_m3": .576}
    assert quantity["adoption_permitted"] is False
    assert result["status"] == "unresolved"
    assert result["independent_rereading_verified"] is False


@pytest.mark.asyncio
async def test_contradiction_withholds_otherwise_usable_geometry(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    packet = review_for(env)
    packet["member_types"][0]["cross_section"]["width_mm"]["value"] = 900
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=packet,
        validated_geometry=geometry_for(env))
    assert result["preview"]["quantity_preview"] is None
    assert "dimension_mismatch" in result["unresolved_reasons"]


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["session_id", "organization_id", "actor_id"])
async def test_review_preserves_authorization(persistent_correspondence, field):
    env = persistent_correspondence
    view = await persist(env)
    with pytest.raises(HarnessStateError):
        await review.IndependentReadingReviewService(env["service"]).preview(
            **{**env["ctx"], field: uuid4()}, expected_version=view["version"],
            independent_review=review_for(env))


@pytest.mark.asyncio
async def test_invalid_and_stale_session_versions_are_rejected(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    service = review.IndependentReadingReviewService(env["service"])
    for value in (None, True, 0, -1):
        with pytest.raises(HarnessStateError, match="INVALID_EXPECTED_VERSION"):
            await service.preview(**env["ctx"], expected_version=value)
    with pytest.raises(HarnessStateError, match="VERSION_CONFLICT"):
        await service.preview(**env["ctx"], expected_version=view["version"]+1)


@pytest.mark.asyncio
async def test_stale_review_packet_suppresses_all_details_without_invalidating_good_session(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    before = await snapshot(env)
    packet = review_for(env)
    packet["correspondence_digest"] = "0"*64
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=packet)
    assert result["status"] == "stale"
    assert result["preview"] is result["binding"] is None
    assert result["unresolved_reasons"] == ["independent_review_binding_stale"]
    assert await snapshot(env) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("source", [0, 1])
async def test_source_changed_before_review_invalidates_and_hides_payload(persistent_correspondence, source):
    env = persistent_correspondence
    view = await persist(env)
    env["paths"][source].write_bytes(b"synthetic source changed before independent comparison")
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=review_for(env))
    assert result["status"] == "stale"
    assert result["checkpoint_status"] == "INVALIDATED"
    assert result["preview"] is result["binding"] is None
    after = await snapshot(env)
    assert after["member_count"] == 0
    assert after["metadata"]["harness"]["paused"] is True


@pytest.mark.asyncio
async def test_source_changed_during_comparison_discards_review_and_quantities(persistent_correspondence, monkeypatch):
    env = persistent_correspondence
    view = await persist(env)
    original = review.compare_independent_reading
    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        env["paths"][1].write_bytes(b"synthetic original changed while computing review")
        return result
    monkeypatch.setattr(review, "compare_independent_reading", change)
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=review_for(env),
        validated_geometry=geometry_for(env))
    assert result["preview"] is None
    assert result["status"] == "stale"
    assert result["unresolved_reasons"] == ["correspondence_changed_during_independent_review"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["pause", "human_candidate", "parent_status"])
async def test_interleaved_parent_or_human_changes_suppress_old_review(persistent_correspondence, monkeypatch, change):
    env = persistent_correspondence
    view = await persist(env)
    inspect = env["service"].inspect
    calls = 0
    async def interleaved(**context):
        nonlocal calls
        calls += 1
        if calls == 2:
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
        return await inspect(**context)
    monkeypatch.setattr(env["service"], "inspect", interleaved)
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=review_for(env))
    assert calls == 2
    assert result["preview"] is result["binding"] is None


@pytest.mark.asyncio
async def test_paused_resume_revalidates_original_source(persistent_correspondence):
    env = persistent_correspondence
    view = await persist(env)
    service = review.IndependentReadingReviewService(env["service"])
    paused = await env["service"].control(**env["ctx"], expected_version=view["version"], action="pause")
    result = await service.preview(**env["ctx"], expected_version=paused["version"],
                                   independent_review=review_for(env))
    assert result["preview"] is None
    resumed = await env["service"].control(**env["ctx"], expected_version=paused["version"], action="resume")
    result = await service.preview(**env["ctx"], expected_version=resumed["version"],
                                   independent_review=review_for(env))
    assert result["preview"]["summary"]["comparison_status"] == "matched"


@pytest.mark.asyncio
async def test_caller_mutation_while_waiting_cannot_replace_snapshot(persistent_correspondence, monkeypatch):
    env = persistent_correspondence
    view = await persist(env)
    packet = review_for(env)
    inspect = env["service"].inspect
    async def mutate(**context):
        packet["instances"][0]["orientation_degrees"]["value"] = 180
        return await inspect(**context)
    monkeypatch.setattr(env["service"], "inspect", mutate)
    result = await review.IndependentReadingReviewService(env["service"]).preview(
        **env["ctx"], expected_version=view["version"], independent_review=packet)
    assert result["preview"]["independent_review"]["instances"][0]["orientation_degrees"]["value"] == 90
    assert packet["instances"][0]["orientation_degrees"]["value"] == 180

