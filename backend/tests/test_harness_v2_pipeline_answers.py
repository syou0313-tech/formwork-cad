import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace


RUNNER = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/run_answers.py"
spec = importlib.util.spec_from_file_location("run_answers", RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_role_substitute_matches_number_and_type():
    answer = {"役目": "基礎伏図", "図名の文字": "", "根拠": runner.DEVELOPMENT}
    send = runner.AnswerMock({"Q2-test": answer})
    question = SimpleNamespace(number="Q2-test", qid="Q2", base="Q2", shown={})
    selected = asyncio.run(send(question, 1, None, "", ""))
    assert json.loads(selected["raw_response"]) == answer
    question.number = "Q2-other"
    assert asyncio.run(send(question, 1, None, "", ""))["役目"] == "不明"


def test_plan_missing_from_box_titles_gets_a_native_boundary_question():
    from src.services.harness_v2 import s1_page_roles as s1
    from tests.test_harness_v2_s1 import fig, row, truth_page

    main = fig(1, (40, 50, 800, 700), title="B断面")
    detail = fig(2, (850, 150, 950, 300), title="A断面")
    page = truth_page([main, detail])
    page_role = row("基礎伏図")
    result = s1.split_figures(page, page_role, "test.pdf", "tag")
    (question,) = result["questions"]
    assert question["図"] == [main["number"]]
    assert not result["figures"][0]["読む"] and result["figures"][1]["読む"]

    answer = {"選んだ": "分かれている（境目を示す）", "文字": "基礎伏図", "指した": [[50, 80, 730, 650]]}
    ledger = {"受けた": {}, "受けない": []}
    s1.apply_split_answers(result, page_role, "p1", s1.load_synonyms(),
                           {question["番号"]: answer}, "人", {1: (1191, 842)}, ledger)
    assert question["状態"] == "閉じた"
    assert result["figures"][2]["役目"] == "基礎伏図"
    assert not result["figures"][2]["読む"] and result["figures"][2]["流し直し待ち"]


def test_redrawn_boundary_with_an_outside_dimension_endpoint_keeps_its_question_open():
    from src.services.harness_v2 import s1_page_roles as s1
    from tests.test_harness_v2_s0 import _mixed_page
    from tests.test_harness_v2_s1 import fig, row, truth_page

    raw, boxes = _mixed_page()
    main = fig(1, boxes[0]["bbox"], title="B断面")
    page = truth_page([main])
    role = row("基礎伏図")
    db = s1.load_synonyms()
    split = s1.split_figures(page, role, "test.pdf", "tag", db)
    (question,) = split["questions"]
    answer = {"選んだ": "分かれている（境目を示す）", "文字": "基礎伏図", "指した": [[121, 100, 400, 300]]}
    s1.apply_split_answers(split, role, "p1", db, {question["番号"]: answer}, "人",
                           {1: raw.size}, {"受けた": {}, "受けない": []})
    rebuilt = s1.recheck_drawn_regions(split, role, page, raw, db)

    (drawing,) = rebuilt["figures"]
    assert drawing["所属の保留"] == 1
    assert question["状態"] == "直す待ち"
    assert question["受けなかった答え"]["所属の保留"] == 1
    assert split["figures"][-1]["答え待ち"] == question["番号"]
    assert not split["figures"][-1]["読む"]
