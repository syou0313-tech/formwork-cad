import asyncio
import json
from types import SimpleNamespace

import pytest

from src.services.harness_v2 import gates, pipeline, pipeline_s8
from src.services.harness_v2.question_payload import QUESTION_IDS


def test_real_mock_calls_exclude_reused_and_unsent_attempts(tmp_path, monkeypatch):
    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(b"synthetic source")

    def run(stage, given_pdf, intake, out, *, transport, answers, replay):
        assert (stage, given_pdf, intake, answers, replay) == ("S7", pdf, None, {}, None)
        question = SimpleNamespace(qid="Q10", base="Q10", shown={}, number="height", stage="S7")
        asyncio.run(transport(question, 1, b"crop", "", ""))
        pipeline.save_json(out / "S7.json", {"questions": [
            {"番号": "open", "状態": "開いている"},
            {"番号": "verify", "状態": "人の確認待ち"},
            {"番号": "verify", "状態": "人の確認待ち"},
            {"番号": "repair", "状態": "直す待ち"},
            {"番号": "done", "状態": "閉じた"},
        ], "gate": {"上流がずれる原因": [["面の根拠が不足", 2]]}})
        return {
            "段": stage, "門": gates.PROVISIONAL, "割合": 0.25,
            "内訳": {
                "Q10": {"試行": 2, "段の記録に入った答え": 1},
                "Q11": {"試行": 0, "送信できない": 1},
            },
        }

    monkeypatch.setattr(pipeline, "run_stage", run)
    result = pipeline_s8.measure_stage("S7", pdf, tmp_path, mock="normal")
    assert set(result["代役への呼び出し"]) == QUESTION_IDS
    assert result["代役への呼び出し"]["Q10"] == 1
    assert result["代役への呼び出し"]["Q11"] == 0
    assert result["原図を切り出した呼び出し"] == {"Q10": 1}
    assert result["内訳"]["Q10"]["試行"] == 2
    assert result["未対応の人への問い"] == 3
    assert result["上流がずれる原因"] == [["面の根拠が不足", 2]]


@pytest.mark.parametrize(("stop", "code"), [(None, 0), ("S8", 3), ("S2", 75)])
def test_building_pass_yields_each_stage_and_preserves_a_measured_stop(
    tmp_path, monkeypatch, stop, code
):
    visited = []

    def launch(command, *, check):
        assert not check
        assert command[:2] == ["bash", "yield.sh"]
        assert command[-2] == "--stage"
        stage = command[-1]
        visited.append(stage)
        result = code if stage == stop else 0
        if result != 75:
            pipeline.save_json(pipeline_s8.step_path(tmp_path, stage), {
                "段": stage, "門": gates.STOP if result else gates.PROVISIONAL,
            })
        return SimpleNamespace(returncode=result)

    monkeypatch.setattr(pipeline_s8.subprocess, "run", launch)
    assert pipeline_s8.run_building(["launcher", "plan.pdf"], tmp_path, "yield.sh") == code
    summary = json.loads((tmp_path / "S8-通し.json").read_text())
    expected = tuple(f"S{i}" for i in range(9))
    assert tuple(visited) == (expected[:3] if stop == "S2" else expected)
    assert summary["止まった段"] == stop
    assert [row["段"] for row in summary["段ごとの測定"]] == (
        visited[:-1] if code == 75 else visited
    )
    assert summary["流れた段"] == (visited[:-1] if code else visited)
    assert summary["終了値"] == code


def test_existing_stage_provider_can_be_replayed_without_mock_calls(tmp_path, monkeypatch):
    def run(stage, pdf, intake, out, *, transport, answers, replay):
        assert transport is None
        assert replay == tmp_path / "recorded"
        pipeline.save_json(out / "S8.json", {"questions": []})
        return {"段": stage, "門": gates.GO, "内訳": {"Q12": {"試行": 1}}}

    monkeypatch.setattr(pipeline, "run_stage", run)
    result = pipeline_s8.measure_stage(
        "S8", tmp_path / "plan", tmp_path, replay=tmp_path / "recorded",
    )
    assert sum(result["代役への呼び出し"].values()) == 0
    assert result["内訳"]["Q12"]["試行"] == 1


def test_an_existing_output_does_not_reuse_answers_from_another_mock(tmp_path):
    pipeline_s8._bind_provider(tmp_path, "normal", None, {})
    pipeline_s8._bind_provider(tmp_path, "normal", None, {})
    with pytest.raises(ValueError, match="出力先を分けてください"):
        pipeline_s8._bind_provider(tmp_path, "unknown", None, {})
