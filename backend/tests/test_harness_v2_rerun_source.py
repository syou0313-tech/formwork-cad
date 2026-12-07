"""通しの出力を流し直しの元として持たせる道（rerun_source・run_all の後始末・付ける命令）を確かめる。"""

import importlib.util
import json
from pathlib import Path

import pytest

from src.services.harness_v2 import rerun, replay_origin, rerun_source
from src.services.harness_v2.pipeline_view import STAGES

FINGERPRINT = "f" * 64
RECEIPT = {"記録": {"番号": "Q12-S0-gate"}, "試行": [{"番号": "Q12-S0-gate", "型": "Q12", "試行": 1,
                                                    "応答": {"success": True, "ありえない": []}}]}

spec = importlib.util.spec_from_file_location(
    "attach_reading_v2_run", Path(__file__).resolve().parents[1] / "scripts/attach_reading_v2_run.py")
attach_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(attach_script)


def _run(tmp_path, origin="指定の提供元", fingerprint=FINGERPRINT, marker=None, skip=(), name="A", **extra):
    out = tmp_path / "runs" / name
    out.mkdir(parents=True)
    for stage in STAGES:
        if stage in skip:
            continue
        body = {"records": [{"番号": f"{stage}-r", "値": 1}], "questions": [], "原本の指紋": fingerprint,
                "答える相手": origin, "質問の記録": [RECEIPT] if stage == "S0" else [], **extra}
        if origin is None:
            del body["答える相手"]
        (out / f"{stage}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    if marker is not None:
        (out / replay_origin.MARKER).write_text(json.dumps(marker, ensure_ascii=False), encoding="utf-8")
    return out


def test_a_real_run_is_written_with_a_frozen_replay_of_only_the_ai_answers(tmp_path):
    out = _run(tmp_path, marker={"再生元": "/somewhere"})
    result = rerun_source.attach({"pilot": {}, rerun.SOURCE_SKIPPED: "前の理由"}, out, FINGERPRINT)
    source = result[rerun.SOURCE_KEY]
    assert rerun.SOURCE_SKIPPED not in result
    assert source["通しの出力先"] == str(out.resolve()) and source["原本の指紋"] == FINGERPRINT
    assert set(source["答えの出どころ"].values()) == {"指定の提供元"} and source["辿った再生元"] == []
    replay = Path(source["再生元"])
    assert replay == rerun_source.replay_dir(out.resolve())
    frozen = json.loads((replay / "S0.json").read_text(encoding="utf-8"))
    assert frozen == {"原本の指紋": FINGERPRINT, "答える相手": "指定の提供元", "元の答える相手": "指定の提供元",
                      "辿った再生元": [], "質問の記録": [RECEIPT]}
    assert len(list(replay.glob("S*.json"))) == len(STAGES)
    # 凍らせた再生元は、流し直しの確かめ（代役でない・フォルダがある）を通る。
    assert rerun.source_status(result) == {"使える": True, "理由": None}
    assert rerun.standin_replay(replay) is None


@pytest.mark.parametrize("kind", ["stage_origin", "s8_marker"])
def test_a_stand_in_run_is_not_written_and_the_reason_is_kept(tmp_path, kind):
    out = (_run(tmp_path, origin="代役:normal") if kind == "stage_origin"
           else _run(tmp_path, marker={"代役": "normal", "頁の役目の答えの指紋": "x"}))
    previous = {"pilot": {}, rerun.SOURCE_KEY: {"通しの出力先": "/old", "再生元": "/old-replay"}}
    result = rerun_source.attach(previous, out, FINGERPRINT)
    assert rerun.SOURCE_KEY not in result and "代役" in result[rerun.SOURCE_SKIPPED]
    assert not rerun_source.replay_dir(out).exists()
    status = rerun.source_status(result)
    assert not status["使える"] and status["理由"].startswith(rerun.NO_SOURCE) and "代役" in status["理由"]


@pytest.mark.parametrize(("case", "expected"), [("fingerprint", "原本の指紋"), ("missing", "足りません")])
def test_a_run_for_another_drawing_or_with_missing_stages_is_not_written(tmp_path, case, expected):
    out = _run(tmp_path, fingerprint="e" * 64) if case == "fingerprint" else _run(tmp_path, skip=("S9",))
    result = rerun_source.attach({}, out, FINGERPRINT)
    assert rerun.SOURCE_KEY not in result and expected in result[rerun.SOURCE_SKIPPED]


def test_run_all_writes_the_descriptor_after_the_last_stage(tmp_path):
    good = rerun_source.write_descriptor(_run(tmp_path), FINGERPRINT)
    assert good[rerun.SOURCE_KEY]["再生元"]
    saved = json.loads((tmp_path / "runs/A" / rerun_source.DESCRIPTOR).read_text(encoding="utf-8"))
    assert saved == good
    bad = rerun_source.write_descriptor(_run(tmp_path / "x", origin="代役:normal"), FINGERPRINT)
    assert set(bad) == {rerun.SOURCE_SKIPPED}


def test_the_attach_command_checks_the_drawing_and_refuses_while_running(tmp_path):
    out = _run(tmp_path)
    result = {"pilot": {"sha256": FINGERPRINT}, "view_summary": {"版": 1}}
    view = {"版": 1, "原本の指紋": FINGERPRINT, "問い": [], "行": []}
    updated = attach_script.updated_result(result, out, view)
    assert updated["view_summary"] == view and updated[rerun.SOURCE_KEY]["通しの出力先"] == str(out.resolve())
    with pytest.raises(ValueError, match="原本の指紋"):
        attach_script.updated_result(result, out, {**view, "原本の指紋": "e" * 64})
    running = {**result, rerun.KEY: {"状態": rerun.RUNNING, "始めた時刻": rerun.now_text()}}
    with pytest.raises(ValueError, match="流し直し中"):
        attach_script.updated_result(running, out)



# ---- L9 監査の直し: 「録った答え」は出どころを辿れる時だけ受ける -------------------------------------

def test_a_replay_of_a_stand_in_run_is_not_written(tmp_path):
    standin = _run(tmp_path, origin="代役:normal", name="standin")
    replayed = _run(tmp_path, origin="録った答え", name="B", 再生元=str(standin))
    result = rerun_source.attach({}, replayed, FINGERPRINT)
    assert rerun.SOURCE_KEY not in result and "代役" in result[rerun.SOURCE_SKIPPED]


def test_a_replay_through_the_measure_route_is_traced_by_its_s8_marker(tmp_path):
    standin = _run(tmp_path, marker={"代役": "normal"}, name="standin")
    replayed = _run(tmp_path, origin="録った答え", name="B", marker={"再生元": str(standin)})
    assert "代役" in rerun_source.attach({}, replayed, FINGERPRINT)[rerun.SOURCE_SKIPPED]
    real = _run(tmp_path, name="real")
    good = _run(tmp_path, origin="録った答え", name="C", marker={"再生元": str(real)})
    source = rerun_source.attach({}, good, FINGERPRINT)[rerun.SOURCE_KEY]
    assert source["辿った再生元"] == [str(real.resolve())]


@pytest.mark.parametrize(("origin", "extra", "expected"), [
    (None, {}, "答える相手がありません"),
    ("録った答え", {}, "再生元が記録されていません"),
    ("録った答え", {"再生元": "/nonexistent-run"}, "再生元が見つかりません"),
    ("別の何か", {}, "確かめられません"),
])
def test_runs_whose_answers_cannot_be_traced_are_not_written(tmp_path, origin, extra, expected):
    out = _run(tmp_path, origin=origin, **extra)
    assert expected in rerun_source.attach({}, out, FINGERPRINT)[rerun.SOURCE_SKIPPED]


def test_reattaching_after_a_rerun_traces_through_the_frozen_copy_without_a_loop(tmp_path):
    out = _run(tmp_path)
    first = rerun_source.attach({}, out, FINGERPRINT)[rerun.SOURCE_KEY]
    # 流し直しの後、出力先の段は凍らせた写しを再生元にした「録った答え」になる。
    for stage in STAGES:
        path = out / f"{stage}.json"
        body = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**body, "答える相手": "録った答え", "再生元": first["再生元"]},
                                   ensure_ascii=False), encoding="utf-8")
    again = rerun_source.attach({}, out, FINGERPRINT)[rerun.SOURCE_KEY]
    assert again["再生元"] == first["再生元"] and set(again["答えの出どころ"].values()) == {"指定の提供元"}
    assert rerun.standin_replay(again["再生元"]) is None


def test_a_broken_s8_marker_is_a_reason_not_a_crash(tmp_path):
    out = _run(tmp_path)
    (out / replay_origin.MARKER).write_text("{broken", encoding="utf-8")
    body = rerun_source.write_descriptor(out, FINGERPRINT)
    assert set(body) == {rerun.SOURCE_SKIPPED} and "読めません" in body[rerun.SOURCE_SKIPPED]
