import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.services.harness_v2.view_answers import convert_view_answers


def question(number, stage, form, *, label="", choices=(), **fields):
    return {
        "番号": number, "段": stage, "入力の型": form, "候補": list(choices),
        "問いの文": label, "状態": "開いている", **fields,
    }


def convert(questions, responses, *, existing=None):
    return convert_view_answers({"問い": questions}, responses, existing_answers=existing)


def test_exact_candidate_matches_and_invalid_candidate_keeps_its_reason():
    accepted = question("accepted", "S5", "I3", label="この四角は何ですか", choices=("柱", "杭", "どれでもない"))
    rejected = {**accepted, "番号": "rejected"}
    placeholder = {**accepted, "番号": "placeholder"}
    result = convert([accepted, rejected, placeholder], {
        "accepted": "柱", "rejected": "柱です", "placeholder": "どれでもない",
    })
    assert result["答え"] == {"accepted": {"選んだ": "柱"}}
    assert result["流し直す段"] == "S5"
    reasons = {item["番号"]: item["理由"] for item in result["直せなかった答え"]}
    assert "候補にありません" in reasons["rejected"]
    assert "この画面からは答えられない型" in reasons["placeholder"]


@pytest.mark.parametrize(("text", "denominator"), [("250", 250), ("１／２５０", 250), ("1/250（寸法の対）", 250)])
def test_scale_uses_positive_integer_and_the_recorded_stage(text, denominator):
    number = "Q-S0-drawing-p1-scale-g1"
    result = convert([question(number, "S2", "I1", choices=("1/250（寸法の対）",))], {number: text})
    assert result == {"答え": {number: {"分母": denominator}}, "直せなかった答え": [], "流し直す段": "S2"}


@pytest.mark.parametrize("text", ["0", "-100", "1/0", "1.5", "およそ250", "1/250（別の説明）"])
def test_invalid_scale_is_reported(text):
    number = "Q-S0-drawing-p1-scale-g1"
    result = convert([question(number, "S2", "I1")], {number: text})
    assert not result["答え"]
    assert result["流し直す段"] is None
    assert "正の整数" in result["直せなかった答え"][0]["理由"]


def test_heights_use_the_original_field_names_with_or_without_projected_metadata():
    gl = "Q-S2-height-block-GL"
    floors = "Q-S2-height-block-floors"
    inputs = [question(gl, "S2", "I1"), question(floors, "S2", "I1", choices=("1FL",))]
    result = convert(inputs, {gl: "−１００", floors: "0"})
    assert result["答え"] == {gl: {"高さ_mm": {"GL": -100}}, floors: {"高さ_mm": {"1FL": 0}}}
    assert result["直せなかった答え"] == []
    result = convert([question(floors, "S2", "I1", 高さの入力=["2FL"])], {floors: "+3000"})
    assert result["答え"] == {floors: {"高さ_mm": {"2FL": 3000}}}


@pytest.mark.parametrize(("names", "text", "reason"), [
    (["GL"], "低い", "整数"),
    (["1FL"], "1", "0"),
    (["2FL", "3FL"], "3000", "この画面からは答えられない型"),
])
def test_height_needs_integer_and_a_single_target(names, text, reason):
    row = question("height", "S2", "I1", 高さの入力=names)
    result = convert([row], {"height": text})
    assert not result["答え"]
    assert reason in result["直せなかった答え"][0]["理由"]


@pytest.mark.parametrize(("stage", "form", "label", "text", "field"), [
    ("S5", "I2", "この輪郭の種類と足りない線を確かめてください", "[1, 2]", "図"),
    ("S4", "I6", "審査の指摘を確かめてください", "このままでよい", "理由"),
    ("S8", "I3", "この線の対の行き先を確かめてください", "部材", "部材番号"),
    ("S9", "I3", "小口と接する辺を確かめてください", "小口", "辺"),
    ("S9", "I3", "読み直した所の値を確かめてください", "どれでもない", "候補"),
    ("S11", "I7", "手拾いした数量と計算式を入力してください", "5", "計算式"),
])
def test_inputs_with_multiple_fields_are_rejected(stage, form, label, text, field):
    row = question("structured", stage, form, label=label, choices=(text,))
    result = convert([row], {"structured": text})
    assert not result["答え"]
    reason = result["直せなかった答え"][0]["理由"]
    assert "この画面からは答えられない型" in reason
    assert field in reason


def test_section_uses_the_original_text_where_the_receiver_explicitly_takes_it():
    row = question("section", "S3", "I3", label="この符号の断面を教えてください", choices=("どれでもない（入力する）",))
    assert convert([row], {"section": "300×450"})["答え"] == {"section": {"文字": "300×450"}}
    assert not convert([row], {"section": "どれでもない（入力する）"})["答え"]
    assert not convert([row], {"section": "矩形"})["答え"]


@pytest.mark.parametrize(("number", "stage", "label", "choice"), [
    ("Q-S1-drawing-p1-untitled", "S1", "図名の確認", "図「断面」の一部"),
    ("pair", "S4", "この符号の部材と位置を確かめてください", "line-1"),
    ("symbol", "S4", "この線に付く符号を確かめてください", "部材の線ではない"),
    ("grid", "S5", "この四角が載る通りを選んでください", "X1 / Y2"),
    ("kind", "S6", "この外形の種類を確かめてください", "庇"),
])
def test_projected_choice_questions_match_each_receiver(number, stage, label, choice):
    row = question(number, stage, "I3", label=label, choices=(choice,))
    assert convert([row], {number: choice})["答え"] == {number: {"選んだ": choice}}


def test_s4_drawn_section_is_not_inferred_from_a_choice():
    row = question("line", "S4", "I3", label="この符号の部材と位置を確かめてください",
                   choices=("line-1",), 受ける形={"選んだ": ["line-1"], "断面": {"原文": "断面の原文"}})
    result = convert([row], {"line": "line-1"})
    assert not result["答え"]
    assert "断面" in result["直せなかった答え"][0]["理由"]


def test_s1_untitled_placeholder_requires_a_drawing_name():
    number = "Q-S1-drawing-p1-untitled"
    choice = "別の図（図名を教える）"
    row = question(number, "S1", "I3", choices=(choice,))
    result = convert([row], {number: choice})
    assert not result["答え"]
    assert "図面の原文" in result["直せなかった答え"][0]["理由"]


def test_restart_is_the_earliest_converted_stage_including_two_digit_stages():
    later = question("later", "S10", "I3", choices=("柱",), 受ける形={"選んだ": ["柱"]})
    earlier = question("earlier", "S9", "I3", choices=("壁",), 受ける形={"選んだ": ["壁"]})
    bad = question("bad", "S1", "I6")
    result = convert([later, earlier, bad], {"later": "柱", "bad": "直す", "earlier": "壁", "missing": "壁"})
    assert result["流し直す段"] == "S9"
    assert set(result["答え"]) == {"earlier", "later"}
    assert {item["番号"] for item in result["直せなかった答え"]} == {"bad", "missing"}


def test_a_question_saved_as_answered_is_eligible_but_unknown_shapes_and_duplicate_ids_are_not():
    saved = question("saved", "S5", "I3", label="この四角は何ですか", choices=("柱",), 状態="回答済み")
    unknown = question("unknown", "S4", "I3", choices=("柱",))
    duplicate = {**saved, "番号": "duplicate"}
    result = convert([saved, unknown, duplicate, dict(duplicate)], {q: "柱" for q in ("saved", "unknown", "duplicate")})
    assert result["答え"] == {"saved": {"選んだ": "柱"}}
    assert {item["番号"] for item in result["直せなかった答え"]} == {"unknown", "duplicate"}


def test_resubmission_keeps_existing_answer_metadata():
    row = question("saved", "S5", "I3", label="この四角は何ですか", choices=("柱",))
    existing = {"saved": {"選んだ": "柱", "答えた人": "確認者"}}
    assert convert([row], {"saved": "柱"}, existing=existing) == {
        "答え": existing, "直せなかった答え": [], "流し直す段": "S5",
    }


def test_cli_adds_to_a_copy_and_reports_conflicts_and_unconverted_answers(tmp_path):
    cmd = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/answers_from_view.py"
    view, responses, base, out = (tmp_path / name for name in ("view.json", "responses.json", "base.json", "out.json"))
    questions = [
        question("choice", "S5", "I3", label="この四角は何ですか", choices=("柱",)),
        question("existing", "S4", "I3", label="この線に付く符号を確かめてください", choices=("部材の線ではない",)),
        question("review", "S2", "I6"),
    ]
    existing = {"existing": {"選んだ": "手拾いにする", "答えた人": "人"}, "manual": {"数量": 1}}
    for path, data in ((view, {"問い": questions}), (base, existing), (responses, {
        "choice": "柱", "review": "直す", "existing": "部材の線ではない",
    })):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    args = [sys.executable, str(cmd), str(view), str(responses), "--base", str(base), "--out", str(out)]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 1, result.stderr
    assert json.loads(base.read_text()) == existing
    assert json.loads(out.read_text()) == {**existing, "choice": {"選んだ": "柱"}}
    diagnostic = json.loads(result.stdout)
    assert diagnostic["流し直す段"] == "S5"
    assert {item["番号"] for item in diagnostic["直せなかった答え"]} == {"existing", "review"}
    assert subprocess.run(args, capture_output=True, text=True).returncode == 2


FOOT = "Q-S7-foot-0123456789abcdef"


def foot(label, **fields):
    return question(FOOT, "S7", "I1", label=label, **fields)


@pytest.mark.parametrize(("label", "shape", "text", "expected"), [
    ("F2（独立基礎）の厚さ（高さ）を教えてください（mm）", {"厚さ_mm": "数値（mm）"}, "450",
     {"対象": "F2", "単位": "mm", "厚さ_mm": 450}),
    ("FP1（柱の台）の高さ（下の独立基礎の天端から台の天端まで）を教えてください（mm）", {"高さ_mm": "数値（mm）"}, "２５０",
     {"対象": "FP1", "単位": "mm", "高さ_mm": 250}),
    ("FP1（柱の台）の高さ", {}, "320.5", {"対象": "FP1", "単位": "mm", "高さ_mm": 320.5}),
    ("F1（独立基礎）の厚さ", {}, "1,200", {"対象": "F1", "単位": "mm", "厚さ_mm": 1200}),
])
def test_foot_thickness_and_height_convert_from_one_number(label, shape, text, expected):
    result = convert([foot(label, 受ける形=shape)], {FOOT: text})
    assert result == {"答え": {FOOT: expected}, "直せなかった答え": [], "流し直す段": "S7"}


def test_foot_uses_the_projected_target_name():
    result = convert([foot("説明", 受ける形={"厚さ_mm": "数値（mm）"}, 対象の名="F9")], {FOOT: "400"})
    assert result["答え"][FOOT]["対象"] == "F9"


@pytest.mark.parametrize("text", ["四百", "0", "-450", "450mm", "1/2"])
def test_foot_bad_number_is_rejected_with_a_reason_and_others_pass(text):
    other = question("Q-S0-d-scale-1", "S2", "I1")
    result = convert([foot("F2（独立基礎）の厚さ", 受ける形={"厚さ_mm": "数値（mm）"}), other],
                     {FOOT: text, other["番号"]: "100"})
    assert result["答え"] == {other["番号"]: {"分母": 100}}
    assert "正の数" in result["直せなかった答え"][0]["理由"]


def test_foot_without_target_or_with_extra_fields_needs_more_input():
    assert "どちらを入力する" in convert([foot("説明")], {FOOT: "400"})["直せなかった答え"][0]["理由"]
    result = convert([foot("F2（独立基礎）の厚さ", 受ける形={"厚さ_mm": "x", "高さ_mm": "y"})], {FOOT: "400"})
    assert "この画面からは答えられない型" in result["直せなかった答え"][0]["理由"]


def test_foot_existing_answer_is_kept_when_different():
    existing = {FOOT: {"対象": "F2", "単位": "mm", "厚さ_mm": 450, "答えた人": "人"}}
    q = foot("F2（独立基礎）の厚さ", 受ける形={"厚さ_mm": "x"})
    different = convert([q], {FOOT: "500"}, existing=existing)
    assert different["答え"] == existing
    assert "既存の答えと内容が異なります" in different["直せなかった答え"][0]["理由"]
    same = convert([q], {FOOT: "450"}, existing=existing)
    assert same["答え"] == existing and not same["直せなかった答え"]


def test_symbol_section_and_point_questions():
    section = question("Q-S3-x", "S3", "I3", label="この符号の断面を教えてください")
    assert convert([section], {"Q-S3-x": "400×750"})["答え"] == {"Q-S3-x": {"文字": "400×750"}}
    assert convert([section], {"Q-S3-x": "あ"})["直せなかった答え"]
    point = question("Q-S5-p", "S5", "I2", label="この符号の支えの位置を図で指してください（点）", 受ける形={"点_紙pt": "点"})
    reason = convert([point], {"Q-S5-p": "100,200"})["直せなかった答え"][0]["理由"]
    assert "点を指す" in reason


def test_earliest_stage_wins_when_answers_span_stages():
    later = foot("F2（独立基礎）の厚さ")
    earlier = question("Q-S0-d-scale-1", "S2", "I1")
    assert convert([later, earlier], {FOOT: "450", earlier["番号"]: "100"})["流し直す段"] == "S2"
