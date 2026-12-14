"""凍結した再生元の識別記録も、保存結果を使う時の入力同一性に含める。"""

import json

import pytest

from src.services.harness_v2 import replay_origin, rerun, rerun_source, saved_run
from src.services.harness_v2.pipeline_view import STAGES


FINGERPRINT = "f" * 64


@pytest.fixture
def snapshot(tmp_path):
    out = tmp_path / "results"
    out.mkdir()
    for stage in STAGES:
        (out / f"{stage}.json").write_text(json.dumps({
            "原本の指紋": FINGERPRINT, "答える相手": replay_origin.PROVIDER, "質問の記録": [],
        }, ensure_ascii=False), encoding="utf-8")
    assert rerun.SOURCE_KEY in rerun_source.write_descriptor(out, FINGERPRINT)
    return out, rerun_source.replay_dir(out)


@pytest.mark.parametrize("change", ["追加", "変更", "削除"])
def test_saved_inputs_detect_changes_to_the_frozen_replay_marker(snapshot, change):
    out, replay = snapshot
    marker = replay / replay_origin.FROZEN_MARKER
    original = marker.read_bytes()
    if change == "追加":
        marker.unlink()
    source, before = saved_run._inputs(out, replay, FINGERPRINT)
    if change == "追加":
        marker.write_bytes(original)
    elif change == "変更":
        marker.write_bytes(original + b"\n")
    else:
        marker.unlink()
    same_source, after = saved_run._inputs(out, replay, FINGERPRINT)
    assert source == same_source
    assert before != after


def test_old_standard_snapshots_without_a_marker_keep_the_same_input_fingerprints(snapshot):
    out, replay = snapshot
    (replay / replay_origin.FROZEN_MARKER).unlink()
    source, first = saved_run._inputs(out, replay, FINGERPRINT)
    same_source, second = saved_run._inputs(out, replay, FINGERPRINT)
    assert source == same_source and first == second
    assert str(replay / replay_origin.FROZEN_MARKER) not in first


@pytest.mark.parametrize("content", ["{broken", '{"記録の種類":"別の記録","版":1}'])
def test_a_broken_frozen_replay_marker_is_rejected_before_saved_inputs_are_used(snapshot, content):
    out, replay = snapshot
    (replay / replay_origin.FROZEN_MARKER).write_text(content, encoding="utf-8")
    with pytest.raises(replay_origin.Untraceable, match=replay_origin.FROZEN_MARKER):
        saved_run._inputs(out, replay, FINGERPRINT)


def test_a_dangling_frozen_marker_link_is_not_treated_as_a_legacy_snapshot(snapshot):
    out, replay = snapshot
    marker = replay / replay_origin.FROZEN_MARKER
    marker.unlink()
    marker.symlink_to(replay / "missing-marker.json")
    with pytest.raises(saved_run.Rejected):
        saved_run._inputs(out, replay, FINGERPRINT)
