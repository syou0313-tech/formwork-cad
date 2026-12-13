import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.services.harness_v2 import s5_stage
from src.services.harness_v2.view_answers import answer_field, convert_view_answers, with_answer_fields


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


def test_support_kind_choice_is_reused_by_the_stage_and_preserves_section_evidence():
    box = [10, 20, 40, 45]
    draft = {"番号": "S5-test", "図": {"頁": "p1", "頁番号": 1, "図": "test", "床の階": "基礎", "頼った値": []},
             "形": {"芯_mm": [10, 20], "bbox_mm": [0, 10, 40, 50]}, "種類": None, "出どころ": None,
             "交点": [{"通り": {"X": "X1", "Y": "Y1"}}], "札": [], "照合": [], "凡例": [], "試行": [],
             "候補": [{"種類": "独立基礎", "記録": "section-test", "差_mm": 0}],
             "切り出し_紙pt": box, "範囲_紙pt": box}
    _, (raw,) = s5_stage._support_record(draft, {})
    number = raw["番号"]
    field = answer_field(raw)
    assert field["種類"] == "候補から選ぶ"
    assert field["候補"] == ["独立基礎", "柱", "基礎の上の台", "杭", "設備の基礎"]

    answer = convert([raw], {number: {"選んだ": "独立基礎"}})
    assert answer["答え"] == {number: {"選んだ": "独立基礎"}} and answer["流し直す段"] == "S5"
    row, (closed,) = s5_stage._support_record(draft, answer["答え"])
    assert closed["状態"] == "閉じた" and row["出どころ"] == "人"
    assert row["値"]["種類"] == "独立基礎" and row["値"]["断面の記録"] == ["section-test"]

    for choice in ("型枠に関係しない", "手拾いにする", "どれでもない"):
        refused = convert([raw], {number: {"選んだ": choice}})
        assert not refused["答え"] and len(refused["直せなかった答え"]) == 1


def test_support_grid_choice_uses_only_stored_intersections():
    choices = ["X1 / Y2", "X2 / Y2"]
    row = question("grid", "S5", "I3", label="この四角が載る通りを選んでください", choices=choices,
                   受ける形={"選んだ": choices, "文字": "候補に無い場合の図面の原文（I4）"})
    assert answer_field(row)["候補"] == choices
    assert convert([row], {"grid": {"選んだ": "X2 / Y2"}})["答え"] == {"grid": {"選んだ": "X2 / Y2"}}
    assert not convert([row], {"grid": {"選んだ": "X3 / Y2"}})["答え"]
    mismatched = {**row, "受ける形": {"選んだ": ["X1 / Y2"]}}
    assert answer_field(mismatched) is None
    assert not convert([mismatched], {"grid": {"選んだ": "X2 / Y2"}})["答え"]


def test_small_part_name_without_checkable_section_has_no_editor():
    row = question("small", "S6", "I3", label="この外形の種類を確かめてください", choices=("庇", "パラペット"))
    field = answer_field(row)
    assert field["種類"] == "未接続" and "断面" in field["理由"] and "長さ" in field["理由"]


def test_fourth_stage_bounding_box_does_not_justify_offering_exclusion():
    row = question("span", "S4", "I3", label="この線に付く符号を確かめてください",
                   choices=("部材の線ではない", "どれでもない（入力する）", "手拾いにする"),
                   見せる図={"頁": 1, "範囲_紙pt": [0, 0, 100, 100], "印": [[10, 20, 80, 30]]})
    field = answer_field(row)
    assert field["種類"] == "未接続" and "候補" not in field
    assert "対象の二本線を一組に特定" in field["理由"] and "通り芯の区間を照合" in field["理由"]
    result = convert([row], {"span": {"選んだ": "部材の線ではない"}})
    assert not result["答え"] and result["直せなかった答え"][0]["理由"] == field["理由"]


@pytest.mark.parametrize(("choices", "reason"), [((), "候補となる線の対"), (("line-1", "line-2"), "原図上の位置")])
def test_fourth_stage_line_ids_are_not_offered_as_drawable_choices(choices, reason):
    row = question("line", "S4", "I3", label="この符号の部材と位置を確かめてください", choices=choices)
    field = answer_field(row)
    assert field["種類"] == "未接続" and reason in field["理由"] and "照合してください" in field["理由"]
    assert not convert([row], {"line": {"選んだ": "line-1"}})["答え"]


def test_guidance_only_questions_stay_open_and_are_not_counted_as_answerable_on_screen():
    row = question("span", "S4", "I3", label="この線に付く符号を確かめてください", choices=("部材の線ではない",))
    counts = {"開いている問い": 125, "今答えられる問い": 121, "今答えられる段ごとの件数": {"S4": 112, "S5": 6, "S6": 3},
              "絞り方": {"今答えられる問い": 121, "一覧の問いが受け持つ問い": 1},
              "今答えられる問いの段・型・状態ごとの件数": [
                  {"段": stage, "入力の型": "I3", "状態": "開いている", "件数": n}
                  for stage, n in (("S4", 112), ("S5", 6), ("S6", 3))],
              "問いの文ごとの件数": [
                  {"段": stage, "問いの文": label, "件数": n, "一覧に入れた件数": displayed}
                  for stage, label, n, displayed in (("S4", "この線に付く符号を確かめてください", 100, 1),
                      ("S4", "この符号の部材と位置を確かめてください", 12, 0),
                      ("S5", "この四角は何ですか", 6, 0), ("S6", "この外形の種類を確かめてください", 3, 0))]}
    updated = with_answer_fields({"問い": [row], "数": counts})
    assert updated["問い"][0]["状態"] == "開いている"
    assert updated["数"]["画面で回答できない問い"] == 115
    assert updated["数"]["今答えられる問い"] == 6 and updated["数"]["開いている問い"] == 125
    assert updated["数"]["今答えられる段ごとの件数"] == {"S4": 0, "S5": 6, "S6": 0}
    assert updated["数"]["今答えられる問いの段・型・状態ごとの件数"] == [
        {"段": "S5", "入力の型": "I3", "状態": "開いている", "件数": 6}]
    assert updated["数"]["問いの文ごとの件数"] == counts["問いの文ごとの件数"]
    assert counts["今答えられる問い"] == 121 and "画面で回答できない問い" not in counts
    legacy = {"今答えられる問い": 1}
    assert with_answer_fields({"問い": [row], "数": legacy})["数"] == legacy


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
    state = "回答済み" if stage in ("S4", "S6") else "開いている"
    row = question(number, stage, "I3", label=label, choices=(choice,), 状態=state)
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


# ---- 型ごとの欄（選んだ・理由・文字） -------------------------------------------

REVIEW = {"選んだ": ["直す", "このままでよい"], "理由": "空は受けない"}


def review(number="review", stage="S4", **fields):
    return question(number, stage, "I6", label="審査の指摘を確かめてください",
                    choices=("直す", "このままでよい"), **{"受ける形": REVIEW, **fields})


@pytest.mark.parametrize("stage", ["S1", "S2", "S3", "S4", "S5", "S6", "S8", "S9", "S10", "S11"])
@pytest.mark.parametrize("chosen", ["直す", "このままでよい"])
def test_review_choice_and_reason_become_the_i6_answer(stage, chosen):
    result = convert([review(stage=stage)], {"review": {"選んだ": chosen, "理由": " 記録と図が合う "}})
    assert result == {"答え": {"review": {"選んだ": chosen, "理由": "記録と図が合う"}},
                      "直せなかった答え": [], "流し直す段": stage}


def test_review_answer_is_what_each_stage_receiver_takes():
    from src.services.harness_v2 import gates
    answer = convert([review()], {"review": {"選んだ": "直す", "理由": "梁のせいを直す"}})["答え"]["review"]
    q = gates.review_question("review", "S4", "4-9", "対象", "理由")
    gates.take_review_answer(q, {"review": answer})
    assert q["状態"] == "直す待ち" and q["答え"]["理由"] == "梁のせいを直す"
    assert "受けなかった答え" not in q


@pytest.mark.parametrize(("fields", "reason"), [
    ({"選んだ": "このままでよい"}, "理由の欄が空"),
    ({"選んだ": "このままでよい", "理由": "  "}, "理由の欄が空"),
    ({"理由": "見た"}, "「直す」か「このままでよい」"),
    ({"選んだ": "保留", "理由": "見た"}, "「直す」か「このままでよい」"),
    ({"選んだ": "直す", "理由": "見た", "文字": "900"}, "選択と理由の欄"),
    ({"選んだ": "直す", "訂正": "900"}, "画面の答えの欄は選んだ・理由・文字と"),
    ({"選んだ": 1, "理由": "見た"}, "文字列"),
    ({"選んだ": "", "理由": ""}, "すべて空"),
])
def test_review_fields_that_the_receiver_refuses_keep_the_reason(fields, reason):
    result = convert([review()], {"review": fields})
    assert not result["答え"] and result["流し直す段"] is None
    assert reason in result["直せなかった答え"][0]["理由"]


def test_s10_fix_needing_a_corrected_value_is_refused_but_keep_is_taken():
    shape = {**REVIEW, "訂正した答え": "I3"}
    manage = review("manage", "S10", 受ける形=shape)
    fixed = convert([manage], {"manage": {"選んだ": "直す", "理由": "柱の符号が違う"}})
    assert not fixed["答え"]
    assert "訂正した答え" in fixed["直せなかった答え"][0]["理由"]
    assert "開いたまま" in fixed["直せなかった答え"][0]["理由"]
    kept = convert([manage], {"manage": {"選んだ": "このままでよい", "理由": "記録どおり"}})
    assert kept["答え"] == {"manage": {"選んだ": "このままでよい", "理由": "記録どおり"}}


# 段の受け取りが原文（文字）をそのまま受ける問い／原文を候補や台帳と照合して捨て得る問いの一覧。
# 受ける側に足す時は、段の受け取りが打った文字を理由なしに捨てないことを確かめてから足す。
FREE_TEXT_TAKEN = [
    # 第3段の断面: 寸法の原文を変換で確かめ、段は {文字} を受ける。
    ("Q-S3-x", "S3", "この符号の断面を教えてください", ("どれでもない（入力する）",),
     {"選んだ": "どれでもない（入力する）", "文字": "400×750"}, {"文字": "400×750"}),
    # 第1段の題の無い図: 図名の原文を s1_page_roles.check_answer が受ける。
    ("Q-S1-drawing-p1-untitled", "S1", "図名の確認", ("図「断面」の一部", "別の図（図名を教える）"),
     {"選んだ": "別の図（図名を教える）", "文字": "基礎伏図"}, {"選んだ": "別の図（図名を教える）", "文字": "基礎伏図"}),
]
FREE_TEXT_REFUSED = [
    # 第4段 4-4: 打った符号を階の台帳と照合する（s4_stage._human_symbol）。まとめに台帳が無く同じ照合ができない。
    ("S4", "この線に付く符号を確かめてください", ("G1", "どれでもない（入力する）"),
     {"選んだ": "どれでもない（入力する）", "文字": "G2"}, "候補から選んでください"),
    ("S4", "この線に付く符号を確かめてください", ("G1", "どれでもない（入力する）"), {"文字": "G2"}, "候補から選んでください"),
    # 第5段の四角の種類: 打った文字が候補に無いと捨てる（s5_stage の 5-2）。
    ("S5", "この四角は何ですか", ("柱", "どれでもない"),
     {"選んだ": "どれでもない", "文字": "壁柱"}, "候補から選んでください"),
    ("S5", "この四角は何ですか", ("柱", "どれでもない"), {"選んだ": "どれでもない"}, "候補から選んでください"),
    ("S5", "この四角が載る通りを選んでください", ("X1 / Y2",), {"文字": "X3"}, "候補から選んでください"),
    ("S6", "この外形の種類を確かめてください", ("庇", "どれでもない"),
     {"選んだ": "どれでもない", "文字": "庇"}, "候補から選んでください"),
    ("S4", "この線に付く符号を確かめてください", ("G1", "どれでもない（入力する）"),
     {"選んだ": "G1", "理由": "見た"}, "理由の欄を受けません"),
    ("S8", "この線の対の行き先を確かめてください", ("部材", "どれでもない"),
     {"選んだ": "どれでもない", "文字": "M1"}, "「部材」か「部材でない（理由を入力）」"),
    ("S9", "読み直した所の値を確かめてください", ("A", "どれでもない"),
     {"選んだ": "どれでもない", "文字": "5"}, "候補"),
    ("S3", "この符号の断面を教えてください", ("どれでもない（入力する）",),
     {"選んだ": "どれでもない（入力する）", "文字": "矩形"}, "幅×せい"),
    ("S1", "図名の確認", ("図「断面」の一部", "別の図（図名を教える）"),
     {"選んだ": "図「断面」の一部", "文字": "基礎伏図"}, "原文の入力を受けません"),
    ("S1", "図名の確認", ("図「断面」の一部", "別の図（図名を教える）"),
     {"選んだ": "別の図（図名を教える）"}, "図面の原文を入力してください"),
]


@pytest.mark.parametrize(("number", "stage", "label", "choices", "fields", "expected"), FREE_TEXT_TAKEN)
def test_free_text_is_taken_only_where_the_stage_takes_the_drawing_text(number, stage, label, choices, fields, expected):
    row = question(number, stage, "I3", label=label, choices=choices)
    assert convert([row], {number: fields}) == {"答え": {number: expected}, "直せなかった答え": [], "流し直す段": stage}


def test_free_text_stages_are_fixed():
    assert {(stage, label) for _, stage, label, *_ in FREE_TEXT_TAKEN} == {
        ("S3", "この符号の断面を教えてください"), ("S1", "図名の確認")}


def test_s1_untitled_text_is_what_the_stage_receiver_takes():
    number, _, label, choices, fields, expected = FREE_TEXT_TAKEN[1]
    row = question(number, "S1", "I3", label=label, choices=choices)
    from src.services.harness_v2 import s1_page_roles
    checked = s1_page_roles.check_answer({**row, "問い": label}, convert([row], {number: fields})["答え"][number])
    assert checked["選んだ"] == expected["選んだ"] and checked["文字"] == "基礎伏図"


@pytest.mark.parametrize(("stage", "label", "choices", "fields", "reason"), FREE_TEXT_REFUSED)
def test_free_text_the_receiver_cannot_take_is_refused_with_a_reason(stage, label, choices, fields, reason):
    number = "Q-S1-drawing-p1-untitled" if stage == "S1" else "q"
    row = question(number, stage, "I3", label=label, choices=choices)
    result = convert([row], {number: fields})
    assert not result["答え"]
    assert reason in result["直せなかった答え"][0]["理由"]


def test_choice_from_the_list_still_passes_where_free_text_is_refused():
    row = question("q", "S5", "I3", label="この四角は何ですか", choices=("柱", "どれでもない"))
    assert convert([row], {"q": {"選んだ": "柱"}})["答え"] == {"q": {"選んだ": "柱"}}


def test_numeric_question_takes_the_text_field_like_the_single_value():
    number = "Q-S0-drawing-p1-scale-g1"
    row = question(number, "S2", "I1")
    assert convert([row], {number: {"文字": "100"}})["答え"] == convert([row], {number: "100"})["答え"]
    assert "文字の欄" in convert([row], {number: {"選んだ": "100"}})["直せなかった答え"][0]["理由"]


def test_cli_accepts_fields_and_reports_the_reason_for_a_review_without_reason(tmp_path):
    cmd = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/answers_from_view.py"
    view, responses, out = (tmp_path / name for name in ("view.json", "responses.json", "out.json"))
    view.write_text(json.dumps({"問い": [review("ok"), review("bad", "S2")]}, ensure_ascii=False), encoding="utf-8")
    responses.write_text(json.dumps({"ok": {"選んだ": "このままでよい", "理由": "合う"},
                                     "bad": {"選んだ": "直す"}}, ensure_ascii=False), encoding="utf-8")
    result = subprocess.run([sys.executable, str(cmd), str(view), str(responses), "--out", str(out)],
                            capture_output=True, text=True)
    assert result.returncode == 1, result.stderr
    assert json.loads(out.read_text()) == {"ok": {"選んだ": "このままでよい", "理由": "合う"}}
    assert json.loads(result.stdout)["直せなかった答え"][0]["番号"] == "bad"
