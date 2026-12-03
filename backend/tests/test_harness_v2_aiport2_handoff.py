"""通常の受付・審査・人の回答を次の手から追跡する。"""

from src.services.harness_v2 import pipeline_ai, s0_intake, s1_page_roles
from src.services.harness_v2.question_payload import Question
from test_harness_v2_c11_stage import member, run
from test_harness_v2_s1 import fig, row, truth_page


def test_s11_final_review_links_its_ai_and_request_numbers():
    result, receipts = run(member())
    record = result["審査"]
    assert record["依頼の番号"] == "S11-review"
    assert record["AI の問い"]["番号"] == receipts["S11-review"]["AI の問い"]["番号"]
    assert [r["番号"] for r in receipts["S11-review"]["採用した段の記録"]] == [record["番号"]]


def test_reference_instruction_has_its_own_version():
    def version(text):
        q = Question("Q12", "review", "棚", "表", shown={"参考の見直しの指示": text})
        return pipeline_ai._signature(q)["版"]

    assert version("参考を見直す") != version("根拠を確かめる")


def test_adjacent_circles_keep_their_own_centres_and_names():
    curves, words = [], []
    for x, name in [(10, "X1"), (22, "X2")]:
        points = [(x+5, 10), (x, 15), (x-5, 10), (x, 5)]
        curves.extend((a, a, b, b) for a, b in zip(points, points[1:] + points[:1]))
        words.append({"bbox": [x-1, 8, x+1, 12], "text": name})
    marks = s0_intake.grid_mark_candidates(curves, words)
    assert [(m["center"], m["text"]) for m in marks] == [((10, 10), "X1"), ((22, 10), "X2")]


def test_untitled_regions_take_separate_titles_in_one_page_question():
    page = truth_page([fig(1, (50, 50, 600, 700), title="基礎伏図", kind="plan"),
                       fig(2, (620, 50, 800, 300)), fig(3, (620, 320, 800, 700)),
                       fig(4, (900, 50, 1100, 300), title="A-A断面", kind="section")])
    page_row = row("基礎伏図")
    split = s1_page_roles.split_figures(page, page_row, "set.pdf", "abcdef123456")
    question, = split["questions"]
    left, right = question["図"]
    answers = {question["番号"]: {"図ごとの答え": {
        left: {"選んだ": "図「基礎伏図」の一部"}, right: {"選んだ": "図「A-A断面」の一部"}}}}
    s1_page_roles.apply_split_answers(split, page_row, "p1", [], answers, "人", {1: (1200, 900)},
                                      {"受けた": {}, "受けない": []})
    assert question["状態"] == "閉じた"
    assert [f["一部とみた図"] for f in split["figures"][1:3]] == ["基礎伏図", "A-A断面"]


def test_matching_receives_the_height_division_table_and_check_from_saved_stage():
    from src.services.harness_v2 import s8_stage

    def receipt(number, table, facts):
        return {"記録": {"番号": number}, "指示文": {"型": "Q12"},
                "資料": {"shown": {"表": table, "検算": facts}}}

    beam = {"行": "beam", "区分": "梁", "値": {"せい_mm": 300}}
    check = {"行": "beam", "何": "せい", "計算値": 300, "照合値": 330}
    scope = receipt("Q12-S7-floor", [beam], [check])
    gate = receipt("Q12-S7-gate", [], [])
    saved = {"質問の記録": [scope, gate], "審査に渡した表": {"表": [], "検算": []}}
    result = s8_stage.review_context(saved, "S7")
    assert result["表"] == [beam]
    assert result["検算"] == [check]


def test_normal_command_delivers_prepared_answers_and_measures_calls(tmp_path):
    from pathlib import Path
    import hashlib
    import json
    import runpy
    from types import SimpleNamespace
    from reportlab.pdfgen.canvas import Canvas
    from src.services.harness_v2 import pipeline

    pdf = tmp_path / "plan.pdf"
    sheet = Canvas(str(pdf))
    sheet.drawString(50, 700, "1F PLAN")
    sheet.line(40, 400, 200, 400)
    sheet.save()
    fixture = tmp_path / "prepared.json"
    fixture.write_text(json.dumps({"原本の指紋": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                                   "人への問い": {}, "AI への問い": {}}))
    cmd = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_all.py"
    args = SimpleNamespace(pdf=pdf, intake=Path("-"), out=tmp_path, answers=fixture, stage="S0",
                           replay=None, mock="normal", live=False, model=pipeline.MODEL,
                           output_tokens=pipeline.OUTPUT_TOKENS)
    runpy.run_path(str(cmd))["_step"](args)
    measured = pipeline.read_json(tmp_path / "S0-通し照会.json")
    assert measured["代役への呼び出し"]["Q12"] == 1
    assert measured["内訳"]["Q12"]["段の記録に入った答え"] == 1


def test_normal_batch_preserves_measured_calls_and_current_stopped_gate(tmp_path, monkeypatch):
    import runpy
    import subprocess
    import sys
    from pathlib import Path
    from src.services.harness_v2 import pipeline

    cmd = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_all.py"
    main = runpy.run_path(str(cmd))["main"]
    monkeypatch.setattr(sys, "argv", [str(cmd), "plan.pdf", "-", str(tmp_path)])
    def child(args, **kwargs):
        stage = args[-1]
        assert stage in ("S0", "S1")
        code = int(stage == "S1")
        measure = {"門": "進めない" if code else "仮で進める", "代役への呼び出し": {"Q12": 1}}
        pipeline.save_json(tmp_path / f"{stage}-通し照会.json", measure)
        pipeline.save_json(tmp_path / f"{stage}-測定.json", {"門": measure["門"]})
        return subprocess.CompletedProcess(args, code)

    monkeypatch.setattr(subprocess, "run", child)
    assert main() == 1
    result = pipeline.read_json(tmp_path / "通し.json")
    assert result["止まった段"] == "S1"
    assert [m["代役への呼び出し"] for m in result["段ごとの測定"]] == [{"Q12": 1}] * 2


def test_measured_command_keeps_the_gate_and_reports_unlinked_accepted_answers(tmp_path, monkeypatch):
    import runpy
    from pathlib import Path
    from src.services.harness_v2 import pipeline, pipeline_s11

    cmd = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_all.py"
    main = runpy.run_path(str(cmd))["main"]
    fixture = tmp_path / "answers.json"
    pipeline.save_json(fixture, {"原本の指紋": "test"})
    result = {"門": "仮で進める", "全部": 8, "決まった": 1,
              "内訳": {"Q3": {"形が通った答え": 8, "段の記録に入った答え": 7}}}
    monkeypatch.setattr(pipeline_s11, "measure_stage", lambda *args, **kwargs: result)
    assert main(["plan.pdf", "-", str(tmp_path), "--stage", "S2", "--answers", str(fixture)]) == 2
    assert pipeline.read_json(tmp_path / "S2-通し照会.json") == result
