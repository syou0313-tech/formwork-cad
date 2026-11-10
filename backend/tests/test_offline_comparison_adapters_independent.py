"""Independent four-arm condition and provenance regressions."""
from copy import deepcopy
import pytest
from src.services.offline_comparison_adapters import freeze_contract, replay_later_stages
from src.services.import_harness_contract import HarnessContractError
from test_offline_comparison_adapters import configurations, packet

@pytest.mark.parametrize("key", ["prompt_sha256", "schema_sha256"])
def test_independent_crosscheck_cannot_change_staged_extraction(key):
    configs=configurations()
    configs["staged_crosscheck_independent"][key]="0"*64
    with pytest.raises(ValueError):freeze_contract(configs)

@pytest.mark.parametrize("key",["model","budget","trials","review_protocol"])
def test_independent_nonempty_placeholder_is_not_fixed_condition(key):
    configs=configurations()
    for config in configs.values():config[key]={"assertion":True}
    with pytest.raises(ValueError):freeze_contract(configs)

@pytest.mark.parametrize("change",["kind","source_digest","geometry_digest"])
def test_independent_synthetic_boundary_or_stale_geometry_never_passes(change):
    data=packet()
    if change=="kind":data["kind"]="original_source_observation"
    elif change=="source_digest":data["correspondence_request"]["source_manifest"][0]["source_sha256"]="b"*64
    else:data["validated_geometry"]["correspondence_digest"]="b"*64
    with pytest.raises((ValueError,HarnessContractError)):replay_later_stages(data)


def test_independent_output_mutation_does_not_certify_new_replay():
    data=packet();before=deepcopy(data)
    first=replay_later_stages(data)
    first.update(adoption_permitted=True,independent_rereading_verified=True,real_method_status="completed",real_metrics={"accuracy":1})
    second=replay_later_stages(data)
    assert not second["adoption_permitted"] and not second["independent_rereading_verified"]
    assert second["real_method_status"]=="not_run" and second["real_metrics"] is None
    assert second["source_freshness"]=="unverified_synthetic_snapshot_only"
    assert second["final_quantity_preview"] is None
    assert data==before
