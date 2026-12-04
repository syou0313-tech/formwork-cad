import importlib.util
import json
import sys
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/answer_loop.py"
spec = importlib.util.spec_from_file_location("answer_loop", PATH)
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)


from src.services.harness_v2 import answer_loop as service

SUMMARY = {"問い": [{"番号": "Q-S7-foot-aa", "段": "S7", "問いの文": "F2（独立基礎）の厚さ",
                     "入力の型": "I1", "候補": [], "状態": "開いている"}], "行": [{"状態": "仮"}]}


def _run(tmp_path, answers, codes=None, **kw):
    calls = []
    codes = iter(codes or [])
    run = kw.pop("run_command", lambda command: calls.append(command) or next(codes, 0))
    report = service.run_answer_loop(Path("p.pdf"), tmp_path / "A", SUMMARY, answers, run_command=run,
                                     scripts=Path("s"), heavy_lock=Path("lock"), **kw)
    return report, calls


def test_run_saves_merged_answers_then_runs_stages_in_order(tmp_path):
    report, calls = _run(tmp_path, {"Q-S7-foot-aa": "450"}, base={"Q-X": {"選んだ": "柱"}}, through="S8")
    saved = json.loads((tmp_path / "A-人の答え.json").read_text(encoding="utf-8"))
    assert saved == {"Q-X": {"選んだ": "柱"}, "Q-S7-foot-aa": {"対象": "F2", "単位": "mm", "厚さ_mm": 450}}
    assert [s["段"] for s in report["流した段"]] == ["S7", "S8"] and report["終了値"] == 0
    assert len(calls) == 2 and calls[1][0] == "flock"


def test_run_stops_at_the_failing_stage_and_reports_the_reason(tmp_path):
    report, _ = _run(tmp_path, {"Q-S7-foot-aa": "450"}, codes=[0, 1], through="S9")
    assert report["終了値"] == 3 and "S8" in report["理由"] and len(report["流した段"]) == 2


def test_nothing_converted_means_nothing_is_run(tmp_path):
    report, calls = _run(tmp_path, {"Q-S7-foot-aa": "四百"}, through="S7")
    assert report["終了値"] == 4 and report["直せなかった答え"] and not calls
    assert not (tmp_path / "A-人の答え.json").exists()


def _view_builder(summary, code):
    def build(out, view_out):
        if summary is not None:
            (view_out / service.VIEW_FILE).write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        return code
    return build


@pytest.mark.parametrize("code", [0, 1])
def test_made_summary_is_success_even_when_too_many_questions_flag_exits_one(tmp_path, code):
    made = {"問い": [], "行": [{"状態": "確定"}], "数": {"多すぎる": {"件数": 9}}}
    report, _ = _run(tmp_path, {"Q-S7-foot-aa": "450"}, through="S7", view_out=tmp_path / "V",
                     build_view=_view_builder(made, code))
    assert report["終了値"] == 0 and report["問いが多すぎる"] is True
    assert report["後"]["表示用のまとめ"]["行の状態"] == {"確定": 1}


def test_summary_not_made_is_the_only_failure(tmp_path):
    report, _ = _run(tmp_path, {"Q-S7-foot-aa": "450"}, through="S7", view_out=tmp_path / "V",
                     build_view=_view_builder(None, 2))
    assert report["終了値"] == 3 and "作れませんでした" in report["理由"]


def test_make_view_script_returns_zero_and_flags_too_many_separately(tmp_path, monkeypatch):
    path = PATH.with_name("make_view.py")
    spec2 = importlib.util.spec_from_file_location("make_view_cli", path)
    mv = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(mv)
    monkeypatch.setattr(mv, "make_view", lambda *a: {"数": {"多すぎる": {"件数": 3}}})
    monkeypatch.setattr(sys, "argv", ["make_view.py", str(tmp_path), "--commit", "abcdef1"])
    assert mv.main() == 0


def test_stage_range_runs_from_the_first_affected_stage_through_the_end():
    assert service.stage_range("S5", "S7") == ["S5", "S6", "S7"]
    with pytest.raises(ValueError):
        service.stage_range("S7", "S3")


def test_commands_heavy_stages_take_the_lock_and_no_lock_means_none():
    commands = dict(service.build_commands(Path("a.pdf"), Path("o"), Path("x.json"), "S7", "S9", Path("rp"),
                                           Path("lock"), Path("s")))
    assert "flock" not in commands["S7"] and commands["S8"][:5] == ["flock", "-w", "1800", "-E", "75"]
    assert commands["S7"][commands["S7"].index("--replay") + 1] == "rp"
    none = dict(service.build_commands(Path("a.pdf"), Path("o"), Path("x.json"), "S8", "S8", None, None, Path("s")))
    assert none["S8"][0] == sys.executable and "--replay" not in none["S8"]
