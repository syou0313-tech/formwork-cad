"""通常の段の付記で再生元の追跡を飛ばさず、確認済みの写しだけを使う。"""

import json
import shutil

import pytest

from src.services.harness_v2 import replay_origin, rerun_source
from src.services.harness_v2.pipeline_view import STAGES


FINGERPRINT = "f" * 64


def _stage(folder, origin, *, stage="S0", **extra):
    folder.mkdir(parents=True, exist_ok=True)
    body = {"原本の指紋": FINGERPRINT, "質問の記録": [], **extra}
    if origin is not None:
        body["答える相手"] = origin
    (folder / f"{stage}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return folder


def _frozen_marker(folder):
    (folder / replay_origin.FROZEN_MARKER).write_text(
        json.dumps({"記録の種類": replay_origin.FROZEN_FORMAT, "版": 1}, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("kind", ["normal", "legacy", "marked"])
@pytest.mark.parametrize(("origin", "reason"), [
    ("代役:normal", "代役"),
    (None, "答える相手がありません"),
    ([], "代役"),
    ("別の何か", "確かめられません"),
])
def test_original_provider_note_does_not_override_the_actual_origin(tmp_path, kind, origin, reason):
    name = "old-再生の答え" if kind == "legacy" else kind
    folder = _stage(tmp_path / name, origin, 元の答える相手=replay_origin.PROVIDER, 辿った再生元=[])
    if kind == "marked":
        _frozen_marker(folder)
    with pytest.raises(replay_origin.Untraceable, match=reason):
        replay_origin.trace(folder, "S0")


@pytest.mark.parametrize("kind", ["normal", "legacy", "marked"])
@pytest.mark.parametrize("origin", [replay_origin.PROVIDER, replay_origin.RECORDED])
def test_an_explicit_stand_in_origin_is_rejected_even_when_the_current_origin_is_allowed(tmp_path, kind, origin):
    name = "old-再生の答え" if kind == "legacy" else kind
    folder = _stage(tmp_path / name, origin, 元の答える相手="代役:normal", 辿った再生元=[])
    if kind == "marked":
        _frozen_marker(folder)
    with pytest.raises(replay_origin.Untraceable, match="代役"):
        replay_origin.trace(folder, "S0")


@pytest.mark.parametrize("name", ["normal", "normal-再生の答え"])
@pytest.mark.parametrize("source_field", ["stage", "marker"])
def test_normal_replay_cannot_hide_a_stand_in_source_with_an_original_provider_note(tmp_path, name, source_field):
    standin = _stage(tmp_path / "standin", "代役:normal")
    extra = {"再生元": str(standin)} if source_field == "stage" else {}
    folder = _stage(tmp_path / name, replay_origin.RECORDED, **extra,
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=[])
    if source_field == "marker":
        (folder / replay_origin.MARKER).write_text(json.dumps({"再生元": str(standin)}), encoding="utf-8")
    with pytest.raises(replay_origin.Untraceable, match="代役"):
        replay_origin.trace(folder, "S0")


def test_normal_replay_still_requires_its_source_despite_an_original_provider_note(tmp_path):
    folder = _stage(tmp_path / "normal", replay_origin.RECORDED,
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=[])
    with pytest.raises(replay_origin.Untraceable, match="再生元が記録されていません"):
        replay_origin.trace(folder, "S0")


@pytest.mark.parametrize("name", ["normal", "normal-再生の答え"])
def test_normal_replay_traces_its_actual_source_instead_of_a_copied_history(tmp_path, name):
    real = _stage(tmp_path / "provider", replay_origin.PROVIDER)
    folder = _stage(tmp_path / name, replay_origin.RECORDED, 再生元=str(real),
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=["unrelated-history"])
    assert replay_origin.trace(folder, "S0") == {
        "元の答える相手": replay_origin.PROVIDER, "辿った再生元": [str(real.resolve())]}


def test_a_legacy_snapshot_still_keeps_its_trace_when_the_original_is_gone(tmp_path):
    history = [str(tmp_path / "removed-original")]
    folder = _stage(tmp_path / "old-再生の答え", replay_origin.RECORDED,
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=history)
    assert replay_origin.trace(folder, "S0") == {
        "元の答える相手": replay_origin.PROVIDER, "辿った再生元": history}


def test_a_new_snapshot_with_a_custom_name_keeps_its_trace_when_original_runs_are_gone(tmp_path):
    real, recorded = tmp_path / "provider", tmp_path / "recorded"
    for stage in STAGES:
        _stage(real, replay_origin.PROVIDER, stage=stage)
        _stage(recorded, replay_origin.RECORDED, stage=stage, 再生元=str(real))
    destination = tmp_path / "custom-replay"
    source = rerun_source.describe(recorded, FINGERPRINT, replay=destination)
    assert source["再生元"] == str(destination)
    assert (destination / replay_origin.FROZEN_MARKER).is_file()
    shutil.rmtree(real)
    shutil.rmtree(recorded)
    assert replay_origin.trace(destination, "S0") == {
        "元の答える相手": replay_origin.PROVIDER, "辿った再生元": [str(real.resolve())]}


@pytest.mark.parametrize("history", [None, [], "not-a-list", 7, [None], [""]])
def test_a_snapshot_with_an_invalid_saved_trace_is_rejected(tmp_path, history):
    folder = _stage(tmp_path / "old-再生の答え", replay_origin.RECORDED,
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=history)
    with pytest.raises(replay_origin.Untraceable, match="辿った再生元の形"):
        replay_origin.trace(folder, "S0")


@pytest.mark.parametrize("content", ["{broken", "[]", '{"記録の種類":"別の記録","版":1}',
                                     '{"記録の種類":"読取v2の凍結した再生元","版":true}'])
def test_a_broken_snapshot_marker_is_not_accepted_even_with_a_legacy_name(tmp_path, content):
    folder = _stage(tmp_path / "old-再生の答え", replay_origin.RECORDED,
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=[])
    (folder / replay_origin.FROZEN_MARKER).write_text(content, encoding="utf-8")
    with pytest.raises(replay_origin.Untraceable, match=replay_origin.FROZEN_MARKER):
        replay_origin.trace(folder, "S0")


@pytest.mark.parametrize("kind", ["directory", "dangling-symlink", "symlink"])
def test_an_invalid_marker_file_cannot_fall_back_to_the_legacy_snapshot_name(tmp_path, kind):
    folder = _stage(tmp_path / "old-再生の答え", replay_origin.RECORDED,
                    元の答える相手=replay_origin.PROVIDER, 辿った再生元=[str(tmp_path / "old-source")])
    marker = folder / replay_origin.FROZEN_MARKER
    if kind == "directory":
        marker.mkdir()
    else:
        target = tmp_path / "marker-target.json"
        if kind == "symlink":
            target.write_text(json.dumps({"記録の種類": replay_origin.FROZEN_FORMAT, "版": 1}), encoding="utf-8")
        marker.symlink_to(target)
    with pytest.raises(replay_origin.Untraceable, match=replay_origin.FROZEN_MARKER):
        replay_origin.trace(folder, "S0")


@pytest.mark.parametrize("source", [["a-run"], {"path": "a-run"}, 7])
def test_an_invalid_source_path_is_rejected_as_untraceable(tmp_path, source):
    folder = _stage(tmp_path / "normal", replay_origin.RECORDED, 再生元=source)
    with pytest.raises(replay_origin.Untraceable, match="再生元の形"):
        replay_origin.trace(folder, "S0")
