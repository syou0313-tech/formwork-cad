"""Network-free synthetic replay regression; no DB fixtures."""
import asyncio
from copy import deepcopy
import pytest
from src.services.offline_comparison import comparison_manifest, replay_stages, replay_review
from src.services.import_harness_contract import HarnessContractError
from test_import_stage_adapter import fixtures
from test_independent_reading_review import fixture

def test_four_real_methods_remain_unsupported_and_unmeasured():
    manifest = comparison_manifest()
    assert len(manifest["real_methods"]) == 4
    assert not manifest["selection_or_rollout_permitted"]
    for method in manifest["real_methods"].values():
        assert method["status"] == "not_run" and method["execution_support"] == "unsupported"
        assert method["metrics"] is None and method["blockers"]

def test_stage_replay_stops_at_faces_and_never_approves():
    outputs, materials = fixtures(); before = deepcopy((outputs, materials))
    result = asyncio.run(replay_stages(outputs, materials))
    assert result["mock_calls"] == ["prepare", "schedule", "plan", "match"]
    assert result["provider_calls"] == 0 and not result["db_harness_executed"]
    assert not result["adoption_permitted"]
    assert result["records"][-1]["artifact"]["unresolved"] == ["E_STAGE_DEFERRED"]
    assert (outputs, materials) == before

def test_callable_cannot_be_supplied_as_mock_payload():
    outputs, materials = fixtures(); outputs["prepare"] = lambda _: None
    with pytest.raises(HarnessContractError, match="invalid_json_type"):
        asyncio.run(replay_stages(outputs, materials))

def test_catalog_mismatch_rejected():
    outputs, materials = fixtures()
    outputs["schedule"]["member_types"][0]["cross_section"]["width_mm"]["value"] = 1
    with pytest.raises(HarnessContractError, match="source_fact_mismatch"):
        asyncio.run(replay_stages(outputs, materials))

def test_missing_stage_not_silently_invented():
    outputs, materials = fixtures(); del outputs["match"]
    with pytest.raises(ValueError, match="exact_four"):
        asyncio.run(replay_stages(outputs, materials))

def test_independent_match_is_not_verified_reading():
    request, packet = fixture(); before = deepcopy((request, packet))
    result = replay_review(request, packet)
    assert result["summary"]["comparison_status"] == "matched"
    assert not result["independent_rereading_verified"] and not result["adoption_permitted"]
    assert result["confirmation"] == "unconfirmed" and result["quantity_preview"] is None
    assert (request, packet) == before

@pytest.mark.parametrize("value", [801, 1600])
def test_review_detects_width_error_without_axis_swap(value):
    request, packet = fixture(); packet["member_types"][0]["cross_section"]["width_mm"]["value"] = value
    result = replay_review(request, packet)
    assert "dimension_mismatch" in {x["code"] for x in result["issues"]}
    assert not result["adoption_permitted"]

def test_stale_review_is_not_rebound():
    request, packet = fixture(); packet["correspondence_digest"] = "c" * 64
    result = replay_review(request, packet)
    assert result["status"] == "stale" and result["independent_review"] is None

def test_non_synthetic_origin_is_rejected():
    request, packet = fixture(); packet["origin"]["kind"] = "original_source_observation"
    with pytest.raises(ValueError, match="synthetic_packet_required"):
        replay_review(request, packet)


def test_synthetic_budget_reservation_and_unknown_hold():
    from src.services.offline_comparison import replay_unknown_budget
    outputs, materials = fixtures()
    result = asyncio.run(replay_stages(outputs, materials))
    budget = result["synthetic_budget"]["ledger"]
    assert budget["actual_billed_usd"] is None
    assert len(budget["attempts"]) == 4
    assert budget["committed_upper_bound_usd"] == "4"
    assert all(x["state"] == "estimated" for x in budget["attempts"])
    unknown = replay_unknown_budget()
    assert unknown["retry_blocked"]
    assert unknown["ledger"]["actual_billed_usd"] is None
    assert unknown["ledger"]["unknown_held_usd"] == "1"
    assert unknown["ledger"]["attempts"][0]["estimated_usd"] is None


def connected_fixture(stage_result):
    """Explicit fixed beam assertions, not values read back from stage output."""
    from src.services.import_harness_contract import canonical_digest
    request, packet = fixture()
    for obj in (request, packet):
        for doc in obj["source_manifest"]: doc["source_sha256"] = "a" * 64
        for ev in obj["trusted_evidence"]: ev["source_sha256"] = "a" * 64
        typ = obj["member_types"][0]
        typ["entity_id"] = "beam-type-B1"
        typ["member_kind"] = "beam"
        typ["mark"]["value"] = "B1"
        typ["cross_section"]["depth_mm"]["value"] = 1200
        typ["cross_section"]["thickness_mm"].update(state="not_applicable", value=None)
        inst = obj["instances"][0]
        inst["source"]["source_sha256"] = "a" * 64
        inst["entity_id"] = "beam-at-X1-Y1"
        inst["mark"]["value"] = "B1"
        # These supplemental assertions are explicitly synthetic, not source OCR.
        for ev in obj["trusted_evidence"]:
            ev["text_quote"] = "Synthetic B1 beam 800 x 1200 mm 1F design-release-1 building-A X1/Y1 90 degrees"
    for coverage in packet["coverage"]: coverage["source_sha256"] = "a" * 64
    packet["correspondence_digest"] = canonical_digest(request)
    catalog = {"kind": "synthetic_fixture", "stage_digests": {
        row["stage"]: canonical_digest(row["artifact"]) for row in stage_result["records"][:4]},
        "request": request,
        "member_types": [{"stage_id": "type1", "observation_id": "type-observation-1", "entity_id": "beam-type-B1"}],
        "instances": [{"stage_id": "instance1", "observation_id": "instance-observation-1", "entity_id": "beam-at-X1-Y1"}]}
    return catalog, packet


def test_explicit_catalog_connects_stage_to_correspondence_and_review():
    from src.services.offline_comparison import bridge_explicit_synthetic_catalog
    result = asyncio.run(replay_stages(*fixtures()))
    catalog, packet = connected_fixture(result)
    bridge = bridge_explicit_synthetic_catalog(result, catalog)
    review = replay_review(bridge["correspondence_request"], packet)
    assert review["summary"]["comparison_status"] == "matched"
    assert not review["adoption_permitted"] and not review["independent_rereading_verified"]
    assert set(bridge["stage_artifacts"]) == {"prepare", "schedule", "plan", "match"}


@pytest.mark.parametrize("change", ["digest", "missing", "identity", "dimension", "source", "page", "context", "link"])
def test_explicit_bridge_rejects_missing_or_changed_bindings(change):
    from src.services.offline_comparison import bridge_explicit_synthetic_catalog
    result = asyncio.run(replay_stages(*fixtures()))
    catalog, packet = connected_fixture(result)
    if change == "digest": catalog["stage_digests"]["plan"] = "c" * 64
    elif change == "missing": catalog["instances"] = []
    elif change == "identity": catalog["instances"][0]["entity_id"] = "wrong"
    elif change == "dimension": catalog["request"]["member_types"][0]["cross_section"]["width_mm"]["value"] = 801
    elif change == "source": catalog["request"]["instances"][0]["source"]["source_sha256"] = "b" * 64
    elif change == "page": catalog["request"]["instances"][0]["source"]["page"] = 1
    elif change == "context": del catalog["request"]["instances"][0]["floor"]
    else: catalog["request"]["instances"][0]["candidate_type_observation_ids"] = []
    with pytest.raises((ValueError, HarnessContractError)):
        bridge_explicit_synthetic_catalog(result, catalog)
