"""画面の数値（I1）・第11段の手拾い（I7）・第8段の線の対の行き先の欄を、段の受け取りと同じ確かめで変換する。

受けた答えは、実際の段の受け取り（s11_stage._manual_input・s8_stage._apply_line_answers）に渡して
捨てられないことを確かめる。受けない答えは理由を返し、問いは開いたまま（答えに入らない）。
"""

import json
import sqlite3
from copy import deepcopy

import pytest

from src.services.harness_v2 import manual_quantity, s8_stage, s11_stage
from src.services.harness_v2.pipeline_view import Questions
from src.services.harness_v2.view_answers import answer_field, convert_view_answers, with_answer_fields

MANUAL = "手拾いした数量と計算式を入力してください"
LINE = "この線の対の行き先を確かめてください"


def convert(questions, responses):
    return convert_view_answers({"問い": questions}, responses)


def rejected(questions, responses):
    result = convert(questions, responses)
    assert not result["答え"] and result["流し直す段"] is None
    return result["直せなかった答え"][0]["理由"]


# ---- 数値（I1）の欄 -------------------------------------------------------------

def numeric(number, stage, label="", **fields):
    return {"番号": number, "段": stage, "入力の型": "I1", "候補": [], "問いの文": label, "状態": "開いている", **fields}


@pytest.mark.parametrize(("question", "expected"), [
    (numeric("Q-S0-drawing-p1-scale-g1", "S2"), {"種類": "縮尺", "単位": "分母"}),
    (numeric("Q-S2-height-b-GL", "S2"), {"種類": "高さ", "単位": "mm", "対象": "GL"}),
    (numeric("Q-S2-height-b-floors", "S2", 候補=["1FL"]), {"種類": "高さ", "単位": "mm", "対象": "1FL"}),
    (numeric("Q-S7-foot-1", "S7", "F2（独立基礎）の厚さ"), {"種類": "厚さ", "単位": "mm", "対象": "F2"}),
    (numeric("Q-S7-foot-2", "S7", "FP1（柱の台）の高さ", 受ける形={"高さ_mm": "x"}),
     {"種類": "高さ", "単位": "mm", "対象": "FP1"}),
])
def test_numeric_field_shows_the_unit_and_target(question, expected):
    field = answer_field(question)
    assert {key: field[key] for key in expected} == expected
    assert field["決まり"]


@pytest.mark.parametrize(("question", "reason"), [
    (numeric("Q-S2-height-b-floors", "S2", 高さの入力=["2FL", "3FL"]), "ほかの階の高さがありません"),
    (numeric("Q-S7-foot-3", "S7", "説明"), "どちらを入力する"),
    (numeric("other", "S5"), "どの欄に数値"),
])
def test_numeric_field_that_cannot_be_taken_says_why(question, reason):
    field = answer_field(question)
    assert field["種類"] == "未接続" and reason in field["理由"]


def test_answer_fields_are_added_to_a_copy_only_for_connected_kinds():
    choice = {"番号": "c", "段": "S5", "入力の型": "I3", "候補": ["柱"], "問いの文": "この四角は何ですか", "状態": "開いている"}
    summary = {"問い": [numeric("Q-S0-d-scale-1", "S2"), choice]}
    original = deepcopy(summary)
    shown = with_answer_fields(summary)
    assert summary == original
    assert shown["問い"][0]["答える欄"]["種類"] == "縮尺" and "答える欄" not in shown["問い"][1]


# ---- 第11段の手拾い（I7） -------------------------------------------------------

def manual_record(**location):
    """第11段が手拾いを問う部材の記録と問い（段と同じ作り方で証明と場所の要約を付ける）。"""
    source = {"番号": "S6-m1", "段": "S6", "状態": "不明", "値": {"種類": "階段"}, "頼った値": [],
              "根拠の位置": {"頁": 3, **location}}
    inquiry = {"番号": "Q-S11-m1", "段": "S11", "手": "11-1", "入力の型": "I7", "問い": MANUAL,
               "理由": "数量を式で出せない", "状態": "開いている",
               "受ける形": {"数量": "数", "単位": ["㎡", "m³"], "根拠": {"図番": "図番", "計算式": "数式"}}}
    source = s11_stage._prepare_manual(source, inquiry)
    s11_stage._show_manual_proof(source, inquiry)
    return source, inquiry


def projected(inquiry, stage="S11"):
    """表示用のまとめに載る形（pipeline_view.Questions が作る問いの本体）。"""
    db = sqlite3.connect(":memory:")
    Questions(db).add(stage, inquiry)
    body, = (json.loads(text) for text, in db.execute("SELECT body FROM question"))
    return {**body, "状態": "開いている"}


FULL = {"図番": "S-3", "通り": "X1-X2/Y1", "切り出し": {"画像の参照": "S-3 の階段の切り出し"}}


def test_projection_carries_the_recorded_drawing_and_which_place_fields_are_missing():
    _, inquiry = manual_record(**FULL)
    body = projected(inquiry)
    assert body["手拾いの場所"] == {"図番": "S-3", "通り": "有る", "切り出し": "有る", "証明の不足": []}
    _, bare = manual_record()
    assert projected(bare)["手拾いの場所"] == {"図番": None, "通り": "無い", "切り出し": "無い", "証明の不足": ["場所"]}
    field = answer_field(projected(bare))
    assert field["種類"] == "手拾い" and field["要る欄"] == ["数量", "単位", "図番", "計算式", "通り", "切り出し"]
    assert answer_field(body)["要る欄"] == ["数量", "単位", "図番", "計算式"] and answer_field(body)["図番"] == "S-3"


@pytest.mark.parametrize(("location", "fields", "expected"), [
    # 式の値そのものを数量に入れた。
    (FULL, {"数量": "12.6", "単位": "㎡", "図番": "S-3", "計算式": "3.5×3.6"},
     {"数量": 12.6, "単位": "㎡", "根拠": {"図番": "S-3", "計算式": "3.5×3.6"}}),
    # 0.01㎡ に丸めた数量で答えた（12.355 → 12.36）。段へは式の値を渡し、段が同じ桁で丸める。
    (FULL, {"数量": "12.36", "単位": "m2", "図番": "S-3", "計算式": "3.5*3.53"},
     {"数量": 3.5 * 3.53, "単位": "㎡", "根拠": {"図番": "S-3", "計算式": "3.5*3.53"}}),
    # コンクリートは 0.001m³。
    (FULL, {"数量": "1.234", "単位": "m³", "図番": "S-3", "計算式": "(1.2+0.034)*1"},
     {"数量": 1.234, "単位": "m³", "根拠": {"図番": "S-3", "計算式": "(1.2+0.034)*1"}}),
    # 記録に通りと切り出しが無い時は、人の入力で場所を補う。
    ({}, {"数量": "4", "単位": "㎡", "図番": "S-5", "計算式": "2×2", "通り": "X3/Y1", "切り出し": "S-5 右下の階段"},
     {"数量": 4.0, "単位": "㎡", "根拠": {"図番": "S-5", "計算式": "2×2", "通り": "X3/Y1",
                                          "切り出し": {"画像の参照": "S-5 右下の階段"}}}),
])
def test_manual_answer_is_what_the_s11_receiver_takes(location, fields, expected):
    source, inquiry = manual_record(**location)
    result = convert([projected(inquiry)], {"Q-S11-m1": fields})
    assert result["直せなかった答え"] == [] and result["流し直す段"] == "S11"
    answer = result["答え"]["Q-S11-m1"]
    assert answer == expected
    fixed = s11_stage._manual_input(source, inquiry, answer)
    assert fixed is not None, "段の受け取りが変換した答えを捨てた"
    assert fixed["状態"] == "手拾い" and fixed["値"]["手拾い"] == answer


@pytest.mark.parametrize(("location", "fields", "reason"), [
    (FULL, {"数量": "12.6", "単位": "㎡", "計算式": "3.5×3.6"}, "図番を入力してください。根拠の無い数量は受けません"),
    (FULL, {"数量": "12.6", "単位": "㎡", "図番": "S-3"}, "計算式を入力してください"),
    (FULL, {"数量": "12.6", "単位": "㎡", "図番": "S-3", "計算式": "3.5×3.7"}, "が合いません"),
    (FULL, {"数量": "12.35", "単位": "㎡", "図番": "S-3", "計算式": "3.5*3.53"}, "12.36"),
    (FULL, {"数量": "12.6", "単位": "m", "図番": "S-3", "計算式": "3.5×3.6"}, "㎡（型枠）か m³"),
    (FULL, {"数量": "0", "単位": "㎡", "図番": "S-3", "計算式": "0"}, "正の数"),
    (FULL, {"数量": "約12", "単位": "㎡", "図番": "S-3", "計算式": "12"}, "正の数"),
    (FULL, {"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "階段一式"}, "＋－×÷"),
    (FULL, {"数量": "12", "単位": "㎡", "図番": "S-4", "計算式": "12"}, "「S-3」"),
    (FULL, {"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "12", "通り": "X9"}, "通りは記録にある"),
    ({}, {"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "12", "切り出し": "右下"}, "通りを入力"),
    ({}, {"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "12", "通り": "X1"}, "切り出しを入力"),
    (FULL, {"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "12", "部材の番号": "M1"}, "数量・単位・図番・計算式"),
    # 段は「不明」を図番・通り・切り出しとして受けない（s11_calculation._text・_valid_grid）。
    ({}, {"数量": "4", "単位": "㎡", "図番": "不明", "計算式": "2×2", "通り": "X3", "切り出し": "右下"}, "図番を図面に"),
    ({}, {"数量": "4", "単位": "㎡", "図番": "S-5", "計算式": "2×2", "通り": "不明", "切り出し": "右下"}, "通りを図面で"),
    ({}, {"数量": "4", "単位": "㎡", "図番": "S-5", "計算式": "2×2", "通り": "X3", "切り出し": "不明"}, "切り出しを図面で"),
    # 寸法を mm のまま入れた式（3000×2000 → 6,000,000㎡）は、手拾い 1 件の上限を超えるので受けない。
    (FULL, {"数量": "6000000", "単位": "㎡", "図番": "S-3", "計算式": "3000*2000"}, "桁が大きすぎます"),
    (FULL, {"数量": "5000.001", "単位": "m³", "図番": "S-3", "計算式": "5000.001"}, "上限 5,000m³"),
])
def test_manual_answer_the_receiver_would_drop_is_refused_with_the_reason(location, fields, reason):
    source, inquiry = manual_record(**location)
    assert reason in rejected([projected(inquiry)], {"Q-S11-m1": fields})


def test_stage_itself_drops_unknown_place_or_a_too_large_quantity_which_is_why_the_view_refuses_them():
    source, inquiry = manual_record()
    unknown = {"数量": 4.0, "単位": "㎡", "根拠": {"図番": "S-5", "計算式": "2×2", "通り": "不明",
                                                 "切り出し": {"画像の参照": "右下"}}}
    assert s11_stage._manual_input(source, inquiry, unknown) is None
    source, inquiry = manual_record(**FULL)
    large = {"数量": 6000000.0, "単位": "㎡", "根拠": {"図番": "S-3", "計算式": "3000*2000"}}
    assert s11_stage._manual_input(source, inquiry, large) is None
    assert s11_stage._manual_input(source, inquiry, {**large, "数量": 5000.0, "根拠": {"図番": "S-3", "計算式": "5000"}})


def test_upper_limit_is_per_unit_and_at_the_limit_is_taken():
    assert not manual_quantity.too_large(5000, "㎡") and manual_quantity.too_large(5000.01, "㎡")
    assert manual_quantity.too_large(6000, "m³") and not manual_quantity.too_large(10 ** 9, "本")
    _, inquiry = manual_record(**FULL)
    taken = convert([projected(inquiry)], {"Q-S11-m1": {"数量": "5000", "単位": "㎡", "図番": "S-3", "計算式": "50×100"}})
    assert taken["答え"]["Q-S11-m1"]["数量"] == 5000.0


def test_manual_answer_needs_the_projected_place_and_a_complete_proof():
    _, inquiry = manual_record(**FULL)
    body = projected(inquiry)
    fields = {"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "12"}
    old = {key: value for key, value in body.items() if key != "手拾いの場所"}
    assert "作り直して" in rejected([old], {"Q-S11-m1": fields})
    broken = {**body, "手拾いの場所": {**body["手拾いの場所"], "証明の不足": ["試した道"]}}
    assert "試した道" in rejected([broken], {"Q-S11-m1": fields})
    grid = {**body, "手拾いの場所": {**body["手拾いの場所"], "通り": "不正"}}
    assert "置き換えられません" in rejected([grid], {"Q-S11-m1": fields})
    assert "計算式" in rejected([body], {"Q-S11-m1": "12"})


def test_formula_reader_is_shared_with_the_receiver():
    assert manual_quantity.evaluate("（３.５＋0.5）×2") == 8.0
    assert manual_quantity.evaluate("2**3") is None and manual_quantity.evaluate("1/0") is None
    assert manual_quantity.matches("3.5×3.6", 12.6) and not manual_quantity.matches("3.5×3.6", 0)


# ---- 第8段の線の対の行き先 -----------------------------------------------------

def line_value(**extra):
    return {"図": "基礎伏図", "線の対": ["L1", "L2"], "線の区間": None, "棟": "A", "階識別子": "1FL", **extra}


def line_stage():
    """台帳に同じ線の部材（G1）と別の階の部材（G2）がある時の、線の対の問いと記録。"""
    row = {"番号": "S8-line-p1", "段": "S8", "状態": "仮", "値": {**line_value(), "行き先": "質問", "問い": "Q-S8-line-p1"},
           "問いの番号": "Q-S8-line-p1", "頼った値": ["p1"]}
    inquiry = {"番号": "Q-S8-line-p1", "段": "S8", "手": "8-2", "入力の型": "I3", "問い": LINE, "理由": "一意に結べない",
               "候補": ["部材", "部材でない（理由を入力）", "どれでもない"], "状態": "開いている",
               "受ける形": {"選んだ": ["部材", "部材でない（理由を入力）", "どれでもない"], "文字": "どれでもない時は I4"}}
    same = {"番号": "G1", "値": line_value()}
    other = {"番号": "G2", "値": line_value(階識別子="2FL")}
    members = {"G1": same, "G2": other}
    aliases = {"G1": ("G1", "梁"), "G2": ("G2", "梁")}
    related = {"G1": {"G1": same}, "G2": {"G2": other}}
    return {"records": [row], "questions": [inquiry]}, members, aliases, related


def apply(answer):
    lines, members, aliases, related = line_stage()
    s8_stage._apply_line_answers(lines, {"Q-S8-line-p1": answer} if answer else {}, members, aliases, related)
    return lines


def line_question():
    return projected(apply(None)["questions"][0], "S8")


def test_stage_lists_only_members_on_the_same_line_and_the_view_shows_them():
    body = line_question()
    assert body["部材の候補"] == ["G1"]
    field = answer_field(body)
    assert field == {"種類": "線の行き先", "部材": "部材", "対象外": "部材でない（理由を入力）",
                     "部材の候補": [{"番号": "G1", "符号": None, "区分": None, "階": None}]}
    rows = [{"番号": "G1", "符号": "G1", "区分": "大梁", "階": "1FL"}]
    shown = with_answer_fields({"行": rows, "問い": [body]})["問い"][0]["答える欄"]
    assert shown["部材の候補"] == rows


@pytest.mark.parametrize(("fields", "expected", "destination"), [
    ({"選んだ": "部材", "部材の番号": "G1"}, {"選んだ": "部材", "部材の番号": "G1"}, {"行き先": "部材", "部材の番号": "G1"}),
    ({"選んだ": "部材でない（理由を入力）", "文字": "仮設の線"}, {"選んだ": "部材でない（理由を入力）", "文字": "仮設の線"},
     {"行き先": "部材でない", "理由": "仮設の線"}),
])
def test_line_answer_is_what_the_s8_receiver_takes(fields, expected, destination):
    result = convert([line_question()], {"Q-S8-line-p1": fields})
    assert result["答え"] == {"Q-S8-line-p1": expected} and result["流し直す段"] == "S8"
    lines = apply(result["答え"]["Q-S8-line-p1"])
    inquiry, row = lines["questions"][0], lines["records"][0]
    assert inquiry["状態"] == "閉じた" and "受けなかった答え" not in inquiry
    assert {key: row["値"][key] for key in destination} == destination and row["状態"] == "確定"


@pytest.mark.parametrize(("fields", "reason"), [
    ({"選んだ": "部材", "部材の番号": "G2"}, "候補にありません"),
    ({"選んだ": "部材"}, "行き先の部材を選んでください"),
    ({"選んだ": "部材", "部材の番号": "G1", "文字": "梁"}, "理由を入力しません"),
    ({"選んだ": "部材でない（理由を入力）"}, "対象外にする理由を入力"),
    ({"選んだ": "部材でない（理由を入力）", "理由": "仮設"}, "文字の欄"),
    ({"選んだ": "部材でない（理由を入力）", "文字": "仮設", "部材の番号": "G1"}, "部材を選びません"),
    ({"選んだ": "どれでもない", "文字": "G9"}, "「部材」か「部材でない（理由を入力）」"),
    ({"選んだ": "部材", "部材の番号": "G1", "数量": "1"}, "部材を選ぶか"),
])
def test_line_answer_the_receiver_would_drop_is_refused(fields, reason):
    assert reason in rejected([line_question()], {"Q-S8-line-p1": fields})


def test_stage_itself_drops_a_member_off_the_line_which_is_why_the_view_refuses_it():
    lines = apply({"選んだ": "部材", "部材の番号": "G2"})
    assert lines["questions"][0]["受けなかった答え"]


def test_summary_without_member_candidates_still_takes_the_out_of_scope_reason():
    body = {key: value for key, value in line_question().items() if key != "部材の候補"}
    assert "作り直して" in rejected([body], {"Q-S8-line-p1": {"選んだ": "部材", "部材の番号": "G1"}})
    taken = convert([body], {"Q-S8-line-p1": {"選んだ": "部材でない（理由を入力）", "文字": "仮設"}})
    assert taken["答え"]["Q-S8-line-p1"]["文字"] == "仮設"
    assert answer_field(body)["部材の候補"] is None
