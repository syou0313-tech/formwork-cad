"""前段監査の柱の方向別の根拠と、建具寸法の再照合を確かめる。"""

import hashlib

import pytest

from src.services.harness_v2 import gates, pipeline, s5_stage, s6_stage
from test_harness_v2_pre6b_joinery import ledger_parts, measured_wall
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s5 import outline


def test_04_column_answer_cannot_carry_a_witness_for_only_one_axis():
    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"].update({
        "縮尺_mm_per_紙pt": 10,
        "通り芯_mm": {"X": {"X1": 350, "X2": 900}, "Y": {"Y1": 350, "Y2": 900}},
    })
    raw[1].segments = outline(40, 40, 60, 60) + [line(35, 30, 50, 30)]
    raw[1].words = [mark("C1", 50, 50), mark("200", 42.5, 29)]
    lists["断面"] = [{
        "番号": "column-section", "状態": "確定", "値": {
            "符号": "C1", "部材の種類": "柱", "階": "基礎", "断面": {"幅_mm": 200, "せい_mm": 200},
        },
    }]
    args = truth, roles, base, lists, {"符号": [], "スパン": []}, raw
    original, = s5_stage.run_stage(*args)["支え"]
    number = original["問いの番号"]
    witnesses = original["値"]["片寄りの根拠"]
    assert witnesses["X"] and not witnesses["Y"]
    answer = {"片寄り_mm": {"X": 150, "Y": 150}, "単位": "mm", "照合した寸法": witnesses}
    revised = s5_stage.run_stage(*args, answers={number: answer})
    measured, = revised["支え"]
    assert measured["状態"] != "確定"
    assert measured["値"]["片寄りの軸別の状態"]["Y"] == "仮"
    assert any(q["番号"] == number and q["状態"] == "開いている" for q in revised["questions"])


def test_06_saved_pipeline_passes_grounded_window_defaults_to_shape_stage(monkeypatch, tmp_path):
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(b"synthetic")
    sha = hashlib.sha256(b"synthetic").hexdigest()
    out = tmp_path / "records"
    out.mkdir()
    truth = {"source_sha256": sha, "pages": []}
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: truth)
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *_: {})
    monkeypatch.setattr(pipeline, "PipelineAI", lambda *a, **kw: _AI())
    monkeypatch.setattr(pipeline, "stage_receipts", lambda *_: {})
    healthy = {**gates.outcome({}, {}), "決まった": 0, "全部": 0, "割合": 0}
    for stage in pipeline.STAGES[:pipeline.STAGES.index("S6")]:
        pipeline.save_json(out / f"{stage}.json", {
            "records": [], "questions": [], "gate": healthy, "原本の指紋": sha, "意味の辞書": [],
        })

    seen = []

    def shape(*_args, **kwargs):
        seen.append(kwargs["evidence"])
        return {"records": [], "questions": [], "gate": healthy}

    monkeypatch.setattr(pipeline.s6, "run_stage", shape)
    settings = {"窓の仮の高さの既定": {"高さ_mm": 900, "根拠": "合成の設定記録"}}
    pipeline.run_stage("S6", source, tmp_path / "intake", out, shape_settings=settings)
    assert seen[0]["窓の仮の高さの既定"] == settings["窓の仮の高さの既定"]
    assert pipeline.read_json(out / "S6.json")["形の設定"] == settings
    pipeline.run_stage("S6", source, tmp_path / "intake", out)
    assert seen[1] == seen[0]


class _AI:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def for_stage(self, *_args, **_kwargs):
        return None


@pytest.mark.parametrize("corrected_width, expected", [("1,200", False), ("1,000", True)])
def test_07_corrected_joinery_dimensions_are_compared_to_the_original_plan(corrected_width, expected):
    table, marks = ledger_parts()
    marks[0]["伏図の幅_mm"] = 1000
    marks[0]["頼った値"] = ["plan-width"]
    walls = [measured_wall()]
    _, questions, _, _ = s6_stage._door_ledger(table, marks, walls, [], None, {})
    number = questions[0]["番号"]
    answer = {
        "選んだ": "窓", "幅": corrected_width, "高さ": "800", "個数": "1個",
        "根拠": {"頁": 2, "bbox_紙pt": [0, 0, 50, 20], "記録": "table-row"},
    }
    rows, questions, _, checks = s6_stage._door_ledger(table, marks, walls, [], None, {number: answer})
    row, = rows
    assert (row["状態"] == "確定") is expected
    assert checks == [True]
    assert (questions[0]["状態"] == "閉じた") is expected
    if not expected:
        assert row["値"]["内法の食い違い"][0]["欄"] == "幅_mm"
        assert "plan-width" in row["頼った値"]
