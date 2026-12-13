"""配布する Python モジュールだけを呼ぶ流し直し。外部への送信は使わない。"""

import json
import sys
from pathlib import Path

import pytest

from src.services.harness_v2 import answer_loop, rerun_command
from test_harness_v2_pipeline_view import FINGERPRINT, stages

QUESTION = "Q-S7-foot-aa"
SUMMARY = {"問い": [{"番号": QUESTION, "段": "S7", "問いの文": "F2（独立基礎）の厚さ",
                   "入力の型": "I1", "候補": [], "状態": "開いている"}], "行": []}


def test_worker_subprocess_rebuilds_view_without_git_or_verification_scripts(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    monkeypatch.chdir(tmp_path)
    for index, stage in enumerate(stages()):
        (tmp_path / f"S{index}.json").write_text(json.dumps(stage), encoding="utf-8")
    destination = tmp_path / "表示"
    destination.mkdir()
    assert answer_loop.make_view_subprocess(tmp_path, destination) == 0
    made = json.loads((destination / answer_loop.VIEW_FILE).read_text(encoding="utf-8"))
    assert made["原本の指紋"] == FINGERPRINT
    assert made["作った版"] == rerun_command.source_revision()
    assert made["作った版"].startswith("harness-v2-python-sha256:")


def test_worker_reuses_stage_processing_and_never_refreezes_replay(tmp_path, monkeypatch):
    replay = tmp_path / "replay"
    replay.mkdir()
    # 合成の再生元には応答を入れず、実行の引数だけを調べる。
    source = replay / "S11.json"
    source.write_text(json.dumps({"答える相手": "指定の提供元", "質問の記録": []}))
    original = source.read_bytes()
    saved = tmp_path / "回答.json"
    saved.write_text(json.dumps({QUESTION: {"厚さ_mm": 450}}))
    calls = []

    def run_stage(stage, pdf, intake, out, **options):
        calls.append((stage, pdf, intake, out, options))
        return {"門": "仮で進める", "内訳": {}}

    monkeypatch.setattr(rerun_command.pipeline, "run_stage", run_stage)
    monkeypatch.setattr(rerun_command.pipeline_s11, "inspect_reports", lambda *_: {"状態": "発行保留"})
    pdf = tmp_path / "合成.pdf"
    command = answer_loop.stage_command(pdf, tmp_path, saved, "S11", replay, heavy_lock=None)
    assert command[:4] == [sys.executable, "-m", "src.services.harness_v2.rerun_command", "step"]
    assert rerun_command.main(command[3:]) == 0
    assert calls == [("S11", pdf, None, tmp_path, {"answers": {QUESTION: {"厚さ_mm": 450}}, "replay": replay})]
    assert json.loads((tmp_path / "S11-測定.json").read_text())["帳票の検証"]["状態"] == "発行保留"
    assert source.read_bytes() == original and list(replay.iterdir()) == [source]
    assert not (tmp_path / "流し直しの元.json").exists()


def test_worker_fails_closed_before_touching_a_missing_or_shared_replay(tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    for source in (None, alias):
        with pytest.raises(ValueError, match="再生"):
            answer_loop.run_answer_loop("p.pdf", tmp_path, SUMMARY, {QUESTION: "450"}, replay=source)
    assert not answer_loop.answers_path(tmp_path).exists()


def test_worker_rechecks_standin_at_execution(tmp_path):
    replay = tmp_path / "replay"
    replay.mkdir()
    (replay / "S7.json").write_text(json.dumps({"答える相手": "代役:normal"}))
    with pytest.raises(ValueError, match="代役"):
        rerun_command.main(["step", "p.pdf", str(tmp_path), "--stage", "S7",
                            "--answers", "unused.json", "--replay", str(replay)])


def test_worker_creates_lock_directory_and_keeps_single_stage_lock(tmp_path, monkeypatch):
    lock = tmp_path / "private" / "heavy.lock"
    monkeypatch.setattr(answer_loop, "HEAVY_LOCK", lock)
    commands = []

    def invoke(command):
        commands.append(command)
        if command[0] == "flock":
            assert lock.parent.is_dir()
            return 75
        return 0

    result = answer_loop.run_answer_loop("p.pdf", tmp_path / "run", SUMMARY, {QUESTION: "450"},
                                         replay=tmp_path / "replay", run_command=invoke, heavy_lock=lock)
    assert result["終了値"] == 75 and len(commands) == 2
    assert "flock" not in commands[0]
    assert commands[1][:6] == ["flock", "-w", "1800", "-E", "75", str(lock)]
    assert commands[1].count("flock") == 1


def test_real_step_process_with_celery_logging_proxy_keeps_stdout_for_the_parent(monkeypatch, capfd):
    import logging
    from celery.utils.log import LoggingProxy

    # Celery は親の Python 出力先を置き換える。子は実際に起動し、出力の行き先と終了値を確かめる。
    proxy = LoggingProxy(logging.getLogger(__name__))
    assert not hasattr(proxy, "fileno")
    with monkeypatch.context() as worker:
        worker.setattr(sys, "stderr", proxy)
        code = answer_loop.run_subprocess([
            sys.executable, "-c",
            "import sys; print('stage-output'); print('stage-error', file=sys.stderr); sys.exit(7)",
        ])
    captured = capfd.readouterr()
    assert code == 7
    assert captured.out == ""
    assert set(captured.err.splitlines()) == {"stage-output", "stage-error"}
