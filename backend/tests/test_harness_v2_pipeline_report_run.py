"""帳票までの通しが段ごとに実行枠を返し、門で後続を止める。"""

import json
from types import SimpleNamespace

import pytest

from src.services.harness_v2 import gates, pipeline, pipeline_s8


@pytest.mark.parametrize(("stop", "status"), [(None, 0), ("S9", 3), ("S10", 75)])
def test_report_run_keeps_only_measured_stages(tmp_path, monkeypatch, stop, status):
    visited = []

    def launch(command, *, check):
        assert command[:3] == ["bash", "heavy-yield.sh", "runner"]
        assert command[-2] == "--stage"
        stage = command[-1]
        visited.append(stage)
        code = status if stage == stop else 0
        if code != 75:
            pipeline.save_json(pipeline_s8.step_path(tmp_path, stage), {
                "段": stage, "門": gates.STOP if code else gates.PROVISIONAL,
            })
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(pipeline_s8.subprocess, "run", launch)
    assert pipeline_s8.run_building(
        ["runner"], tmp_path, "heavy-yield.sh", stages=pipeline.STAGES,
    ) == status
    summary = json.loads((tmp_path / "S11-通し.json").read_bytes())
    expected = list(pipeline.STAGES)
    if stop:
        expected = expected[:expected.index(stop) + 1]
    assert visited == expected
    assert summary["流れた段"] == (expected[:-1] if stop else expected)
    assert [row["段"] for row in summary["段ごとの測定"]] == (expected[:-1] if status == 75 else expected)
    assert summary["終了値"] == status
    assert summary["止まった段"] == stop


def test_report_counts_ids_across_stages_in_their_latest_state():
    measurements = [
        {"人への問いの状態": {"q1": "開いている", "q2": "人の確認待ち"}},
        {"人への問いの状態": {"q1": "閉じた", "q2": "人の確認待ち", "q3": "直す待ち"}},
    ]
    assert pipeline_s8.open_question_count(measurements) == 2
