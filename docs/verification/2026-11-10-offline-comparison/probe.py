import asyncio, json, sys
sys.path[:0] = ["/workspace/backend", "/workspace/backend/tests"]
from src.services.offline_comparison import comparison_manifest, replay_stages, replay_review, replay_unknown_budget, bridge_explicit_synthetic_catalog
from test_import_stage_adapter import fixtures
from test_independent_reading_review import fixture
outputs, materials = fixtures()
request, packet = fixture()
result = {"manifest": comparison_manifest(), "stage_component": asyncio.run(replay_stages(outputs, materials)),
          "review_component": replay_review(request, packet), "end_to_end_pipeline": "not_run",
          "real_reading_accuracy": None, "model_cost": None, "human_review_time": None,
          "provider_calls": 0, "unknown_budget_component": replay_unknown_budget()}
assert result["stage_component"]["records"][-1]["artifact"]["unresolved"] == ["E_STAGE_DEFERRED"]
assert result["review_component"]["summary"]["comparison_status"] == "matched"
assert not result["review_component"]["adoption_permitted"]
from test_offline_comparison import connected_fixture
catalog, packet = connected_fixture(result["stage_component"])
bridge = bridge_explicit_synthetic_catalog(result["stage_component"], catalog)
connected_review = replay_review(bridge["correspondence_request"], packet)
assert connected_review["summary"]["comparison_status"] == "matched"
assert not connected_review["adoption_permitted"]
result["synthetic_connected_pipeline"] = {"bridge": bridge, "review": connected_review,
    "mode": "explicit_synthetic_catalog_only_not_real_four_way_comparison"}
print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
