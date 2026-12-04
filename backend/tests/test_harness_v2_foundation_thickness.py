"""独立基礎・基礎柱の厚さ（高さ）: 答えが無ければ不明＋符号ごと 1 件の問い、答えがあれば仮の数量の行になる。"""
from src.services.harness_v2 import s0_intake, s11_stage, s7_foundation
from src.services.harness_v2.s11_calculation import calculate_member

RING = [[0, 0], [800, 0], [800, 1600], [0, 1600]]


def support(number, symbol="SYM", kind="独立基礎", state="確定", **changes):
    value = {"棟": None, "図": "f1", "床の階": "基礎", "階識別子": "基礎", "符号": symbol,
             "種類": "基礎の上の台" if kind == "基礎柱" else kind, "積算の種類": "基礎柱" if kind == "基礎柱" else None,
             "外周_mm": RING, "位置_mm": None, "探索結果": "一つ", **changes}
    return s0_intake.make_record(number, "支えの形", value, state, "線", ["D16"], "確定", page="p1",
                                 check="通った" if state == "確定" else "未")


def test_unanswered_symbols_are_unknown_with_one_question_per_symbol():
    rows, questions = s7_foundation.measure([support("a1", "A"), support("a2", "A"), support("b1", "B")], {})
    assert [r["状態"] for r in rows] == ["不明"] * 3
    assert len(questions) == 2
    assert {q["対象"] for q in questions} == {"A", "B"}
    asked = next(q for q in questions if q["対象"] == "A")
    assert asked["入力の型"] == "I1" and asked["対象の記録"] == ["a1", "a2"]
    assert all(r["値"]["厚さ_mm"] is None and r["問いの番号"] for r in rows)


def test_pending_or_unknown_supports_get_no_question():
    rows, questions = s7_foundation.measure([support("a1", state="不明"), support("a2", 外周_mm=None)], {})
    assert rows == [] and questions == []


def test_positive_answer_makes_confirmed_height_record_from_human():
    _, questions = s7_foundation.measure([support("a1", "A")], {})
    answer = {"対象": "A", "単位": "mm", "厚さ_mm": 600}
    rows, questions = s7_foundation.measure([support("a1", "A")], {questions[0]["番号"]: answer})
    assert rows[0]["状態"] == "確定" and rows[0]["出どころ"] == "人の答え" and rows[0]["値"]["厚さ_mm"] == 600
    assert questions[0]["状態"] == "閉じた"


def test_pedestal_asks_height_from_foundation_top():
    rows, questions = s7_foundation.measure([support("p1", "P", kind="基礎柱")], {})
    assert "天端" in questions[0]["問い"] and questions[0]["受ける形"] == {"高さ_mm": "数値（mm）"}
    answer = {"対象": "P", "単位": "mm", "高さ_mm": 450}
    rows, _ = s7_foundation.measure([support("p1", "P", kind="基礎柱")], {questions[0]["番号"]: answer})
    assert rows[0]["値"]["柱の高さ_mm"] == 450


def test_non_positive_or_wrong_unit_answer_is_asked_again():
    _, questions = s7_foundation.measure([support("a1", "A")], {})
    number = questions[0]["番号"]
    for bad in ({"対象": "A", "単位": "mm", "厚さ_mm": 0}, {"対象": "A", "単位": "mm", "厚さ_mm": -5},
                {"対象": "A", "単位": "cm", "厚さ_mm": 5}, {"対象": "B", "単位": "mm", "厚さ_mm": 5},
                {"対象": "A", "単位": "mm", "厚さ_mm": "600"}):
        rows, qs = s7_foundation.measure([support("a1", "A")], {number: bad})
        assert rows[0]["状態"] == "不明" and qs[0]["状態"] == "開いている" and "受けなかった答え" in qs[0]


def _adopted_member(source, heights):
    value = source["値"]
    if value.get("種類") == "基礎の上の台":
        value["種類"] = value["積算の種類"]
    source["頼った値"] = []
    s11_stage._reconcile_height(source, heights, {})
    return source


def test_unanswered_support_stays_unknown_and_points_to_question_without_guessing():
    src = support("a1", "A")
    rows, questions = s7_foundation.measure([src], {})
    _adopted_member(src, rows)
    row, q = calculate_member(src)
    assert row["状態"] == "不明" and row["値"]["㎡"] is None and row["値"]["m³"] is None
    assert row["問いの番号"] == questions[0]["番号"] and questions[0]["番号"] in row["理由"] and q is None
    assert src["値"].get("高さ_mm") is None


def test_answered_foundation_gives_provisional_side_quantity_with_unconfirmed_list():
    src = support("a1", "A")
    _, questions = s7_foundation.measure([src], {})
    rows, _ = s7_foundation.measure([src], {questions[0]["番号"]: {"対象": "A", "単位": "mm", "厚さ_mm": 600}})
    _adopted_member(src, rows)
    row, q = calculate_member(src)
    assert row["状態"] == "仮" and q is None
    assert row["値"]["㎡"] == 2.88 and row["値"]["m³"] == 0.768  # 周長 4800 × 600 / 体積 0.8 × 1.6 × 0.6
    assert any("底面" in item for item in row["値"]["未確認"]) and any("控除" in item for item in row["値"]["未確認"])
    assert row["状態"] != "確定"


def test_answered_pedestal_also_gets_provisional_row():
    src = support("p1", "P", kind="基礎柱")
    _, questions = s7_foundation.measure([src], {})
    rows, _ = s7_foundation.measure([src], {questions[0]["番号"]: {"対象": "P", "単位": "mm", "高さ_mm": 450}})
    _adopted_member(src, rows)
    row, _ = calculate_member(src)
    assert row["状態"] == "仮" and row["値"]["㎡"] == 2.16 and row["値"]["m³"] == 0.576


def test_provisional_support_does_not_apply_without_positive_height():
    src = support("a1", "A", 高さ_mm=-1)
    src["値"]["種類"] = "独立基礎"
    src["頼った値"] = []
    row, _ = calculate_member(src)
    assert row["状態"] == "不明" and row["値"]["㎡"] is None
