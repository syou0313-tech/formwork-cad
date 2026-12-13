"""高さの未確認と異なる実測を分け、使えない寸法から仮数量を作らない。"""

import pytest

from src.services.harness_v2.s11_calculation import calculate_member
from test_harness_v2_c11_stage import member, row, run


@pytest.mark.parametrize("height", [None, "不明", 3000])
def test_unknown_height_is_not_a_conflict_even_with_a_known_floor(height):
    source = member(高さ_mm=height if height == 3000 else None, 下端_階相対_mm=None)
    reading = row("height", {
        "部材": source["番号"], "柱の高さ_mm": height, "階識別子": "1",
    }, stage="S7", state="不明")
    result, _ = run(source, heights=[reading])
    amount, = result["数量"]
    question = next(q for q in result["questions"] if q["番号"] == amount["問いの番号"])
    assert amount["状態"] == "不明" and amount["値"]["㎡"] is amount["値"]["m³"] is None
    assert "積算入力の食い違い" not in amount["値"]
    pending = amount["値"]["積算入力の未確認"]
    assert pending["高さ_mm"][0] == {"記録": "height", "状態": "不明", "値": height}
    assert "階識別子" in pending and "下端_階相対_mm" in pending
    assert not amount["値"].get("積算入力の根拠")
    assert question["積算入力の未確認"] == pending
    assert "高さの根拠が未確認" in question["理由"] == amount["理由"]
    assert "height" in question["頼った値"]


def test_two_different_measurements_are_shown_on_the_question():
    reading = row("height", {"部材": "column-1", "柱の高さ_mm": 2500}, stage="S7")
    result, _ = run(member(), heights=[reading])
    amount, = result["数量"]
    question = next(q for q in result["questions"] if q["番号"] == amount["問いの番号"])
    assert "積算入力の未確認" not in amount["値"]
    assert question["積算入力の食い違い"] == amount["値"]["積算入力の食い違い"]
    assert {p["値"] for p in question["積算入力の食い違い"]["高さ_mm"]} == {2500, 3000}
    assert "食い違う" in question["理由"] == amount["理由"]


def provisional_beam(**changes):
    source = member(種類="大梁", 幅_mm=400, 長さ_mm=8000, 高さ_mm=700,
                    内法の長さは仮=True, 下端_階相対_mm=None)
    source["状態"] = "仮"
    source["値"].update(changes)
    return source


@pytest.mark.parametrize("changes", [
    {"内法の長さ_mm": 7800}, {"内法の長さ_mm": None}, {"内法の長さ_mm": True},
    {"穴_mm": [[1, 2]]}, {"高さの区間": [{}, {}]}, {"幅の照合": False},
    {"長さの照合": False}, {"接続の照合保留": "面が一致しない"},
    {"積算入力の食い違い": {"高さ_mm": [600, 700]}},
    {"積算入力の未確認": {"高さ_mm": [None]}},
])
def test_provisional_beam_rejects_inconsistent_or_incomplete_dimensions(changes):
    amount, question = calculate_member(provisional_beam(**changes))
    assert amount["状態"] == "不明" and amount["値"]["㎡"] is amount["値"]["m³"] is None
    assert not amount["値"]["計算の根拠"]
    assert amount["理由"] == question["理由"]


@pytest.mark.parametrize("span", [8000, 7999.9876])
def test_provisional_span_accepts_the_precision_used_for_support_faces(span):
    amount, question = calculate_member(provisional_beam(内法の長さ_mm=span))
    assert amount["状態"] == "仮" and question is None
    assert (amount["値"]["㎡"], amount["値"]["m³"]) == (11.2, 2.24)


def test_old_cached_quantity_is_recalculated_without_changing_saved_reports():
    source = provisional_beam(内法の長さ_mm=7800)
    old, _ = run(source)
    old["計算記録の版"] = 3
    saved = old["計算の途中の記録"][source["番号"]]["数量"]
    saved["値"]["㎡"] = 11.2
    result, _ = run(source, previous_result=old)
    assert result["数量"][0]["値"]["㎡"] is None
    assert saved["値"]["㎡"] == 11.2


@pytest.mark.parametrize("measured, expected", [
    (8611.400000000001, 8611.4), (8420.900000000001, 8420.9),
    (3069.800000000003, 3069.8), (9066.799999999996, 9066.8),
    (8000.123400000002, 8000.1234),
])
def test_projection_noise_does_not_change_provisional_calculation_or_formula(measured, expected):
    amount, _ = calculate_member(provisional_beam(長さ_mm=measured, 内法の長さ_mm=expected))
    reference, _ = calculate_member(provisional_beam(長さ_mm=expected, 内法の長さ_mm=expected))
    assert amount["状態"] == "仮"
    assert amount["値"] == reference["値"]
    assert f"内法の長さ {expected}mm" in amount["値"]["計算の根拠"][0]


@pytest.mark.parametrize("measured, span", [(8000.123445, 8000.1234), (8000.1, 8000.1234)])
def test_real_measurement_and_already_rounded_length_keep_their_precision(measured, span):
    amount, _ = calculate_member(provisional_beam(長さ_mm=measured, 内法の長さ_mm=span))
    assert amount["状態"] == "仮"
    assert f"内法の長さ {measured}mm" in amount["値"]["計算の根拠"][0]
