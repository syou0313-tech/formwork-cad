import importlib.util
import json
import sys
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/answer_loop.py"
spec = importlib.util.spec_from_file_location("answer_loop", PATH)
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)


def test_stage_range_runs_from_the_first_affected_stage_through_the_end():
    assert loop.stage_range("S5", "S7") == ["S5", "S6", "S7"]
    assert loop.stage_range("S7", "S7") == ["S7"]
    with pytest.raises(ValueError):
        loop.stage_range("S7", "S3")


def test_commands_are_built_without_running_and_heavy_stages_take_the_lock():
    commands = dict(loop.build_commands(Path("a.pdf"), Path("out/A"), Path("out/A-人の答え.json"), "S7", "S9", Path("rp")))
    assert list(commands) == ["S7", "S8", "S9"]
    light = commands["S7"]
    assert light[0] == sys.executable and light[2:5] == ["a.pdf", "-", "out/A"]
    assert light[light.index("--stage") + 1] == "S7" and light[light.index("--replay") + 1] == "rp"
    assert "flock" not in light
    for stage in ("S8", "S9"):
        assert commands[stage][:5] == ["flock", "-w", "1800", "-E", "75"]


def test_replay_is_omitted_when_not_given():
    (_, command), = loop.build_commands(Path("a.pdf"), Path("o"), Path("x.json"), "S3", "S3")
    assert "--replay" not in command


def _files(tmp_path, answers):
    summary = {"問い": [{"番号": "Q-S7-foot-aa", "段": "S7", "問いの文": "F2（独立基礎）の厚さ",
                         "入力の型": "I1", "候補": [], "状態": "開いている"}], "行": [{"状態": "仮"}]}
    for name, value in (("summary", summary), ("screen", answers), ("base", {"Q-X": {"選んだ": "柱"}})):
        (tmp_path / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def test_run_saves_merged_answers_then_runs_stages_in_order(tmp_path, monkeypatch):
    _files(tmp_path, {"Q-S7-foot-aa": "450"})
    calls = []
    monkeypatch.setattr(loop.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 0})())
    out = tmp_path / "A"
    args = loop.argparse.Namespace(pdf=Path("p.pdf"), out=out, summary=tmp_path / "summary.json",
                                   view_answers=tmp_path / "screen.json", base=tmp_path / "base.json",
                                   replay=None, through="S8", view_out=None)
    report = loop.run(args)
    saved = json.loads((tmp_path / "A-人の答え.json").read_text(encoding="utf-8"))
    assert saved == {"Q-X": {"選んだ": "柱"}, "Q-S7-foot-aa": {"対象": "F2", "単位": "mm", "厚さ_mm": 450}}
    assert [s["段"] for s in report["流した段"]] == ["S7", "S8"] and report["終了値"] == 0
    assert len(calls) == 2 and calls[1][0] == "flock"


def test_run_stops_at_the_failing_stage_and_reports_the_reason(tmp_path, monkeypatch):
    _files(tmp_path, {"Q-S7-foot-aa": "450"})
    codes = iter([0, 1])
    monkeypatch.setattr(loop.subprocess, "run", lambda cmd, **kw: type("R", (), {"returncode": next(codes)})())
    args = loop.argparse.Namespace(pdf=Path("p.pdf"), out=tmp_path / "A", summary=tmp_path / "summary.json",
                                   view_answers=tmp_path / "screen.json", base=None, replay=None,
                                   through="S9", view_out=None)
    report = loop.run(args)
    assert report["終了値"] == 3 and "S8" in report["理由"] and len(report["流した段"]) == 2


def test_nothing_converted_means_nothing_is_run(tmp_path, monkeypatch):
    _files(tmp_path, {"Q-S7-foot-aa": "四百"})
    monkeypatch.setattr(loop.subprocess, "run", lambda *a, **k: pytest.fail("流してはいけない"))
    args = loop.argparse.Namespace(pdf=Path("p.pdf"), out=tmp_path / "A", summary=tmp_path / "summary.json",
                                   view_answers=tmp_path / "screen.json", base=None, replay=None,
                                   through="S7", view_out=None)
    report = loop.run(args)
    assert report["終了値"] == 4 and report["直せなかった答え"]
    assert not (tmp_path / "A-人の答え.json").exists()
