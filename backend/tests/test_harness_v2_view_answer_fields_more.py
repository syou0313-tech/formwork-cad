"""画面の欄の続き（L3）: 第9段の小口の辺・読み直した値、第2段の複数階の高さ、候補の無い審査（I6）。

受けた答えは実際の段の受け取り（s9_answers.apply_answer・s2_levels.answer_floors）に渡し、
元の記録を直すこと（黙って捨てないこと）を確かめる。受けない答えは理由を返す。
"""

import json
import sqlite3
from copy import deepcopy

import pytest

from src.services.harness_v2 import s2_levels, s9_answers, s9_reread
from src.services.harness_v2.pipeline_view import Questions
from src.services.harness_v2.view_answers import answer_field, convert_view_answers


def projected(inquiry, stage):
    db = sqlite3.connect(":memory:")
    Questions(db).add(stage, inquiry)
    body, = (json.loads(text) for text, in db.execute("SELECT body FROM question"))
    return {**body, "状態": "開いている"}


def convert(question, fields):
    return convert_view_answers({"問い": [question]}, {question["番号"]: fields})


def rejected(question, fields):
    result = convert(question, fields)
    assert not result["答え"] and result["流し直す段"] is None
    return result["直せなかった答え"][0]["理由"]


# ---- 第9段: 小口と接する辺 -------------------------------------------------------

LONG, SHORT, STRAY = [[0, 0], [1000, 0]], [[0, 0], [0, 500]], [[5, 5], [6, 6]]


def ends_stage():
    source = {"番号": "S6-m1", "値": {"種類": "基礎梁"}, "頼った値": [], "辺ごとの接する物": [
        {"辺": LONG, "接する物": "不明", "接する部材の候補": ["S6-m2", "S6-gone", "S6-m1"]},
        {"辺": SHORT, "接する物": "小口"},
    ]}
    book = {"S6-m1": source, "S6-m2": {"番号": "S6-m2", "値": {}, "頼った値": []}}
    question = {"番号": "Q-S9-ends-S6-m1", "段": "S9", "手": "9-2b", "対象": "S6-m1 の小口", "入力の型": "I3",
                "問い": "小口と接する辺を確かめてください", "理由": "件数が合わない", "状態": "開いている",
                "候補": ["小口", "部材に接する", "地盤に接する", "どれでもない"], "頼った値": ["S9-ends-S6-m1"],
                "受ける形": {"選んだ": ["小口", "部材に接する", "地盤に接する", "どれでもない"], "文字": "I4"},
                "辺の元記録": "S6-m1", "確かめる辺": [{"辺": LONG}, {"辺": SHORT}, {"辺": STRAY}]}
    question["選べる辺"] = s9_answers.edge_options(question, book)
    return question, book


def test_stage_lists_only_edges_and_members_its_receiver_can_take():
    question, _ = ends_stage()
    assert question["選べる辺"] == [
        {"辺": LONG, "接する物": "不明", "接する部材の候補": ["S6-m2"]},
        {"辺": SHORT, "接する物": "小口", "接する部材の候補": []},
    ]
    field = answer_field(projected(question, "S9"))
    assert field["種類"] == "小口の辺" and field["候補"] == ["小口", "部材に接する", "地盤に接する"]
    assert [item["番号"] for item in field["辺"]] == ["1", "2"]


@pytest.mark.parametrize(("fields", "expected", "contact"), [
    ({"選んだ": "部材に接する", "辺": "1", "接する部材": "S6-m2"},
     {"選んだ": "部材に接する", "辺": LONG, "接する部材": "S6-m2"}, "S6-m2"),
    ({"選んだ": "小口", "辺": "2"}, {"選んだ": "小口", "辺": SHORT}, "小口"),
    ({"選んだ": "地盤に接する", "辺": "1"}, {"選んだ": "地盤に接する", "辺": LONG}, "地盤"),
])
def test_ends_answer_is_what_the_s9_receiver_takes(fields, expected, contact):
    question, book = ends_stage()
    result = convert(projected(question, "S9"), fields)
    answer = result["答え"][question["番号"]]
    assert answer == expected and result["流し直す段"] == "S9"
    accepted, change = s9_answers.apply_answer(question, answer, book, {})
    assert change is not None, "段の受け取りが元の記録の辺を直さなかった"
    edge = next(e for e in change["辺ごとの接する物"] if e["辺"] == expected["辺"])
    assert edge["接する物"] == contact


@pytest.mark.parametrize(("fields", "reason"), [
    ({"選んだ": "どれでもない", "文字": "庇"}, "辺は、選んだ・辺・接する部材"),
    ({"選んだ": "どれでもない"}, "から選んでください"),
    ({"選んだ": "小口"}, "確かめる辺を選んでください"),
    ({"選んだ": "小口", "辺": "3"}, "辺の候補にありません"),
    ({"選んだ": "小口", "辺": "一"}, "辺の候補にありません"),
    ({"選んだ": "部材に接する", "辺": "1"}, "接する部材を選んで"),
    ({"選んだ": "部材に接する", "辺": "1", "接する部材": "S6-gone"}, "接する部材の候補にありません"),
    ({"選んだ": "部材に接する", "辺": "2", "接する部材": "S6-m2"}, "接する部材の候補にありません"),
    ({"選んだ": "小口", "辺": "1", "接する部材": "S6-m2"}, "部材に接する時だけ"),
    ({"選んだ": "小口", "辺": "1", "理由": "見た"}, "辺は、選んだ・辺・接する部材"),
])
def test_ends_answer_the_receiver_would_drop_is_refused(fields, reason):
    question, _ = ends_stage()
    assert reason in rejected(projected(question, "S9"), fields)


def test_stage_itself_keeps_an_off_candidate_member_without_fixing_the_edge():
    question, book = ends_stage()
    _, change = s9_answers.apply_answer(question, {"選んだ": "部材に接する", "辺": LONG, "接する部材": "S6-gone"}, book, {})
    assert change is None


def test_ends_without_projected_or_with_no_usable_edges_cannot_be_answered():
    question, _ = ends_stage()
    body = projected(question, "S9")
    old = {k: v for k, v in body.items() if k != "選べる辺"}
    assert "作り直して" in rejected(old, {"選んだ": "小口", "辺": "1"})
    assert answer_field({**body, "選べる辺": []})["種類"] == "未接続"
    assert "辺" in rejected(body, "小口")


def test_single_edge_may_be_omitted():
    question, book = ends_stage()
    one = {**projected(question, "S9"), "選べる辺": question["選べる辺"][1:]}
    assert convert(one, {"選んだ": "小口"})["答え"][question["番号"]] == {"選んだ": "小口", "辺": SHORT}


# ---- 第9段: 読み直した所の値 ----------------------------------------------------

def reread_stage():
    source = {"番号": "S5-c1", "値": {"幅_mm": 400, "せい_mm": 600}, "頼った値": []}
    info = {"型": "Q5", "値の欄": {"幅_mm": "幅", "せい_mm": "せい"}, "見せる値": {}}
    choices = [{"幅": 400, "せい": 650}, {"幅": 400}, "どれでもない"]
    question = {"番号": "Q-S9-reread-1", "段": "S9", "手": "9-3", "対象": "C1 の断面", "入力の型": "I3",
                "問い": "読み直した所の値を確かめてください", "理由": "食い違う", "状態": "開いている",
                "候補": choices, "頼った値": ["S9-reread-1"], "受ける形": {"選んだ": choices, "文字": "I4"},
                "読み直した元記録": "S5-c1", "読み直した欄": info}
    question["採れる候補"] = s9_reread.takeable_choices(choices, source, info)
    return question, {"S5-c1": source}


def test_reread_shows_only_candidates_the_receiver_writes_back():
    question, _ = reread_stage()
    assert question["採れる候補"] == [0]
    field = answer_field(projected(question, "S9"))
    assert field == {"種類": "読み直しの値", "候補": [{"番号": "1", "値": {"幅": 400, "せい": 650}}]}


def test_reread_answer_is_the_recorded_candidate_and_the_receiver_writes_it_back():
    question, book = reread_stage()
    result = convert(projected(question, "S9"), {"候補の番号": "1"})
    answer = result["答え"][question["番号"]]
    assert answer == {"選んだ": {"幅": 400, "せい": 650}}
    _, change = s9_answers.apply_answer(question, answer, book, {})
    assert change is not None and change["値"] == {"幅_mm": 400, "せい_mm": 650} and change["出どころ"] == "人"


@pytest.mark.parametrize(("fields", "reason"), [
    ({"候補の番号": "2"}, "書き戻せる候補にありません"),
    ({"候補の番号": "3"}, "書き戻せる候補にありません"),
    ({"候補の番号": "x"}, "書き戻せる候補にありません"),
    ({"選んだ": "どれでもない", "文字": "450"}, "候補に無い値はこの問いでは受けません"),
    ({"候補の番号": "1", "文字": "450"}, "候補に無い値はこの問いでは受けません"),
])
def test_reread_answer_the_receiver_would_not_write_back_is_refused(fields, reason):
    question, _ = reread_stage()
    assert reason in rejected(projected(question, "S9"), fields)


def test_stage_itself_does_not_write_back_free_text_or_an_unmapped_candidate():
    question, book = reread_stage()
    assert s9_answers.apply_answer(question, {"選んだ": "どれでもない", "文字": "450"}, book, {})[1] is None
    assert s9_answers.apply_answer(question, {"選んだ": {"幅": 400}}, book, {})[1] is None


def test_reread_without_projection_or_takeable_candidates_cannot_be_answered():
    question, _ = reread_stage()
    body = projected(question, "S9")
    assert "作り直して" in rejected({k: v for k, v in body.items() if k != "採れる候補"}, {"候補の番号": "1"})
    assert answer_field({**body, "採れる候補": []})["種類"] == "未接続"


# ---- 第2段: 複数階の高さ ---------------------------------------------------------

FLOORS = "Q-S2-height-A-floors"


def floors_question(names=("1FL", "2FL", "3FL"), others=None):
    return {"番号": FLOORS, "段": "S2", "入力の型": "I1", "問いの文": "棟 A の各階の FL", "候補": list(names),
            "状態": "開いている", "ほかの階の高さ_mm": {} if others is None else others}


def ledger(heights=None):
    book = {"階": {n: {"高さ_1階基準_mm": v} for n, v in (heights or {}).items()},
            "階高": {}, "GL": None, "区画の FL": []}
    return {"棟": {"A": book}, "records": [], "questions": [], "summary": {}}


def test_floor_field_lists_each_floor_and_the_known_ones():
    field = answer_field(floors_question(others={"4FL": 12000}))
    assert field["種類"] == "階ごとの高さ" and field["階"] == ["1FL", "2FL", "3FL"]
    assert field["ほかの階"] == {"4FL": 12000} and field["単位"] == "mm"


def test_floor_answer_is_what_answer_floors_takes():
    question = floors_question(others={"4FL": 12000})
    result = convert(question, {"階ごと": {"1FL": "0", "2FL": "4,000".replace(",", ""), "3FL": "＋8000"}})
    answer = result["答え"][FLOORS]
    assert answer == {"高さ_mm": {"1FL": 0, "2FL": 4000, "3FL": 8000}}
    taken = s2_levels.answer_floors(ledger({"4FL": 12000}), "A", answer["高さ_mm"])
    assert taken.get("結果") != "打ち直し" and taken["階"]["3FL"]["高さ_1階基準_mm"] == 8000


@pytest.mark.parametrize(("given", "others", "reason"), [
    ({"1FL": "0", "2FL": "4000"}, {}, "3FLの高さを入力"),
    ({"1FL": "0", "2FL": "4000", "3FL": "8000", "5FL": "9"}, {}, "問いに無い階"),
    ({"1FL": "100", "2FL": "4000", "3FL": "8000"}, {}, "基準の0"),
    ({"1FL": "0", "2FL": "4000.5", "3FL": "8000"}, {}, "2FL の高さを mm の整数"),
    ({"1FL": "0", "2FL": "8000", "3FL": "4000"}, {}, "上の階の床の高さは下の階より大きく"),
    ({"1FL": "0", "2FL": "4000", "3FL": "13000"}, {"4FL": 12000}, "上の階の床の高さは下の階より大きく"),
])
def test_floor_answer_that_answer_floors_would_refuse_is_refused(given, others, reason):
    question = floors_question(others=others)
    assert reason in rejected(question, {"階ごと": given})
    values = {}
    for name, text in given.items():
        try:
            values[name] = int(text)
        except ValueError:
            values[name] = text
    if set(values) == {"1FL", "2FL", "3FL"}:
        assert s2_levels.answer_floors(ledger(others), "A", values).get("結果") == "打ち直し"


def test_floor_question_without_projected_heights_or_with_bad_names_is_not_taken():
    question = floors_question()
    old = {k: v for k, v in question.items() if k != "ほかの階の高さ_mm"}
    assert "作り直して" in rejected(old, {"階ごと": {"1FL": "0", "2FL": "1", "3FL": "2"}})
    assert answer_field(old)["種類"] == "未接続"
    bad = floors_question(names=("1FL", "屋上"))
    assert "階または基準面" in rejected(bad, {"階ごと": {"1FL": "0", "屋上": "1"}})
    assert "階ごとの欄" in rejected(question, {"階ごと": {"1FL": "0", "2FL": "1", "3FL": "2"}, "文字": "1"})


def test_single_floor_height_is_also_checked_against_the_other_floors():
    single = floors_question(names=("2FL",), others={"1FL": 0, "3FL": 8000})
    assert convert(single, "4000")["答え"] == {FLOORS: {"高さ_mm": {"2FL": 4000}}}
    assert "下の階より大きく" in rejected(single, "9000")


# ---- 候補の無い審査（第1段など）と、訂正値が要る審査 ------------------------------------

def review(**fields):
    return {"番号": "Q-S1-p-review-f1", "段": "S1", "入力の型": "I6", "問いの文": "リストの頁が無い: 全体",
            "候補": [], "状態": "開いている",
            "受ける形": {"選んだ": ["直す", "このままでよい"], "理由": "空は受けない"}, **fields}


def test_review_without_candidates_gets_the_two_choices():
    assert answer_field(review()) == {"種類": "審査", "候補": ["直す", "このままでよい"]}
    taken = convert(review(), {"選んだ": "このままでよい", "理由": "リストは別冊で受け取った"})
    assert taken["答え"] == {"Q-S1-p-review-f1": {"選んだ": "このままでよい", "理由": "リストは別冊で受け取った"}}


def test_review_that_needs_a_corrected_value_offers_keep_only_and_odd_candidates_are_not_connected():
    shape = {"選んだ": ["直す", "このままでよい"], "理由": "x", "訂正した答え": "I3"}
    assert answer_field(review(段="S10", 受ける形=shape))["候補"] == ["このままでよい"]
    assert answer_field(review(候補=["直す", "保留"]))["種類"] == "未接続"


def test_view_answers_do_not_change_the_question_given():
    question, _ = ends_stage()
    body = projected(question, "S9")
    before = deepcopy(body)
    answer_field(body)
    convert(body, {"選んだ": "小口", "辺": "1"})
    assert body == before


# ---- 段の側で捨てる道を無くす（L3 の残り 2 点） -------------------------------------------

def test_reread_candidate_with_tuples_still_applies_after_passing_through_the_summary():
    question, book = reread_stage()
    choices = [{"幅": 400, "せい": 650, "範囲": (1, 2)}, "どれでもない"]
    question.update(候補=choices, 受ける形={"選んだ": choices, "文字": "I4"})
    question["採れる候補"] = s9_reread.takeable_choices(choices, book["S5-c1"], question["読み直した欄"])
    assert question["採れる候補"] == [0]
    answer = convert(projected(question, "S9"), {"候補の番号": "1"})["答え"][question["番号"]]
    assert answer == {"選んだ": {"幅": 400, "せい": 650, "範囲": [1, 2]}}  # JSON を通って tuple が list に変わる
    accepted, change = s9_answers.apply_answer(question, answer, book, {})
    assert change is not None and change["値"] == {"幅_mm": 400, "せい_mm": 650}
    assert accepted["答え"] == {"選んだ": choices[0]}  # 段の候補そのものを記録する
    assert s9_answers.apply_answer(question, {"選んだ": {"幅": 400, "せい": 650, "範囲": [1, 3]}}, book, {}) == (None, None)


def height_stage(names, heights):
    from src.services.harness_v2 import s2_foundation
    book = {"階": {n: {"高さ_1階基準_mm": v} for n, v in heights.items()}, "階高": {}, "GL": None, "区画の FL": []}
    q = {"番号": FLOORS, "棟": "A", "状態": "開いている", "高さの入力": list(names)}
    ledger = {"棟": {"A": book}, "records": [], "questions": [q], "summary": {}}
    return s2_foundation, ledger, q


def test_height_the_stage_refuses_leaves_the_reason_and_stays_open():
    stage, ledger, q = height_stage(["2FL"], {"1FL": 0, "3FL": 8000})
    stage._apply_height_answers(ledger, {FLOORS: {"高さ_mm": {"2FL": 9000}}})
    assert q["状態"] == "開いている" and "答え" not in q
    assert "2FL 9000 mm" in q["受けなかった答え"] and "3FL 8000 mm" in q["受けなかった答え"]
    assert ledger["棟"]["A"]["階"].get("2FL") is None


def test_height_without_every_floor_leaves_the_reason():
    stage, ledger, q = height_stage(["2FL", "3FL"], {"1FL": 0})
    stage._apply_height_answers(ledger, {FLOORS: {"高さ_mm": {"2FL": 4000}}})
    assert q["状態"] == "開いている" and "2FL・3FL" in q["受けなかった答え"]


def test_height_the_stage_takes_closes_the_question_without_a_refusal():
    stage, ledger, q = height_stage(["2FL"], {"1FL": 0, "3FL": 8000})
    stage._apply_height_answers(ledger, {FLOORS: {"高さ_mm": {"2FL": 4000}}})
    assert q["状態"] == "閉じた" and "受けなかった答え" not in q


def plain_question(choices):
    return {"番号": "Q-S9-x", "段": "S9", "手": "9-3", "対象": "x", "入力の型": "I3", "候補": list(choices),
            "頼った値": ["S9-x"]}


@pytest.mark.parametrize(("selected", "kind"), [(400.0, float), (400, int)])
def test_choice_matches_the_candidate_of_the_same_type_first(selected, kind):
    accepted, _ = s9_answers.apply_answer(plain_question([400, 400.0, "どれでもない"]), {"選んだ": selected}, {}, {})
    assert type(accepted["答え"]["選んだ"]) is kind


def test_choice_falls_back_to_the_same_value_when_no_type_matches():
    accepted, _ = s9_answers.apply_answer(plain_question([(1, 2), "どれでもない"]), {"選んだ": [1, 2]}, {}, {})
    assert accepted["答え"]["選んだ"] == (1, 2)


def test_refusal_names_the_previous_answer_when_candidates_changed():
    question = plain_question(["小口", "どれでもない"])
    assert s9_answers.apply_answer(question, {"選んだ": "旧の候補"}, {}, {}) == (None, None)
    reason = s9_answers.refusal(question, {"選んだ": "旧の候補"})
    assert "旧の候補" in reason and "候補が変わった" in reason
    assert "文字" in s9_answers.refusal(question, {"選んだ": "どれでもない"})
