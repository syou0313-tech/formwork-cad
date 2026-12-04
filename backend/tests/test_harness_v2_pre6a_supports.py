"""監査 5〜7。支えと形状の段で人へ渡した問いを再び入力する。"""

from src.services.harness_v2 import s0_intake, s5_stage, s6_stage
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s5 import foundation_plan, outline


def test_05_selected_original_edge_closes_the_waiting_support():
    args = foundation_plan()
    # A dashed original is excluded from automatic closure but can be selected on the drawing.
    stroke = line(10, 62, 10, 38)
    args[-1][1].segments[3] = (*stroke[:5], True, stroke[6])
    before = s5_stage.run_stage(*args)
    (waiting,) = [r for r in before["支え"] if r["値"].get("輪郭が閉じない")]
    assert waiting["値"]["原線"] == [0, 1, 2]
    assert before["gate"][s5_stage.EXIT] == [0, 1]

    reply = {"選んだ": "独立基礎", "原線": [3], "辺_紙pt": [[10, 61], [10, 39]]}
    after = s5_stage.run_stage(*args, answers={waiting["問いの番号"]: reply})
    (support,) = [r for r in after["支え"] if r["番号"] == waiting["番号"]]
    assert support["状態"] == "確定"
    assert support["値"]["種類"] == "独立基礎"
    assert support["値"]["断面_mm"] == [200, 220]
    assert set(support["値"]["原線"]) == {0, 1, 2, 3}
    assert any(q["番号"] == waiting["問いの番号"] and q["状態"] == "閉じた" for q in after["questions"])
    assert after["梁"][0]["値"]["内法の長さ_mm"] == 600
    assert after["gate"][s5_stage.EXIT] == [1, 1]


def test_06_human_offset_cannot_override_a_conflicting_printed_dimension_without_evidence():
    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"].update({
        "縮尺_mm_per_紙pt": 10,
        "通り芯_mm": {"X": {"X1": 350, "X2": 900}, "Y": {"Y1": 350, "Y2": 900}},
    })
    raw[1].segments = outline(40, 40, 60, 60) + [line(35, 30, 50, 30), line(30, 35, 30, 50)]
    raw[1].words = [mark("C1", 50, 50), mark("200", 42.5, 29), mark("150", 31, 42.5, direction="v")]
    lists["断面"] = [{
        "番号": "column-section", "状態": "確定", "値": {
            "符号": "C1", "部材の種類": "柱", "階": "基礎", "断面": {"幅_mm": 200, "せい_mm": 200},
        },
    }]
    args = (truth, roles, base, lists, {"符号": [], "スパン": []}, raw)
    before = s5_stage.run_stage(*args)
    (column,) = before["支え"]
    witnesses = {r["値"]["軸"]: r for r in before["records"] if r["対象"] == "片寄りに使える寸法線"}
    assert {axis: row["値"]["寸法_mm"] for axis, row in witnesses.items()} == {"X": 200, "Y": 150}
    assert all(row["根拠の位置"]["紙の上の位置"]["bbox_pt"] for row in witnesses.values())
    assert column["値"]["線の片寄り_mm"] == [150, 150]

    reply = {"片寄り_mm": {"X": 150, "Y": 150}, "単位": "mm"}
    after = s5_stage.run_stage(*args, answers={column["問いの番号"]: reply})
    (checked,) = after["支え"]
    assert checked["状態"] == "不明"
    assert checked["値"].get("片寄り_mm") is None
    assert witnesses["X"]["番号"] in checked["頼った値"]
    assert any(q["番号"] == column["問いの番号"] and q["状態"] == "開いている" for q in after["questions"])


def support_shelf():
    return s0_intake.shelf_record(
        "shelf-support", "先に読んだ支え", {"図": "plan", "通り": {"X": "X1", "Y": "Y1"},
                                      "断面_mm": [200, 300]},
        "S0 0-3", "5-1", "先読み", "別図にある候補", "DETAIL", [1, 2, 3, 4], [],
    )


def test_07_support_shelf_conflict_keeps_both_values_and_rechecks_the_beam():
    args = foundation_plan()
    shelf = support_shelf()
    before = s5_stage.run_stage(*args, shelves=[shelf])
    (held,) = [r for r in before["支え"] if r["状態"] == "仮"]
    assert held["値"]["断面_mm"] == [200, 220]
    assert before["gate"][s5_stage.EXIT] == [0, 1]

    reply = {"選んだ": held["番号"], "確認した値": {"断面_mm": [200, 220]},
             "根拠の記録": "section", "根拠の位置": held["根拠の位置"]}
    after = s5_stage.run_stage(*args, shelves=[shelf], answers={held["問いの番号"]: reply})
    (support,) = [r for r in after["支え"] if r["番号"] == held["番号"]]
    assert support["状態"] == "確定"
    saved = next(r["仮置き"] for r in after["棚"] if r["番号"] == shelf["番号"])
    assert saved["最初の読み"]["断面_mm"] == [200, 300]
    assert saved["後の読み"][0]["断面_mm"] == [200, 220]
    assert support["差し替え"]["前の値"] and support["差し替え"]["時刻"]
    assert "section" in support["頼った値"]
    assert any(q["番号"] == held["問いの番号"] and q["状態"] == "閉じた" for q in after["questions"])
    assert after["梁"][0]["値"]["内法の長さ_mm"] == 600
    assert after["gate"][s5_stage.EXIT] == [1, 1]


def test_07_shape_shelf_conflict_consumes_answer_and_keeps_prior_reading():
    truth, roles, base, lists, symbols, raw = foundation_plan()
    lists["断面"].append({
        "番号": "beam-section", "状態": "確定",
        "値": {"符号": "FG1", "部材の種類": "大梁", "断面": {"幅_mm": 100, "せい_mm": 150}},
        "根拠の位置": {"頁": "LIST", "bbox_mm": None, "紙の上の位置": {"bbox_pt": [5, 6, 8, 9]}},
    })
    symbols["スパン"][0]["値"].update({"階識別子": "基礎", "寸法の文字_mm": 600, "寸法の記録": "dim"})
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    shelf = s0_intake.shelf_record(
        "shelf-beam", "先に読んだ梁", {"図": "plan", "床の階": "基礎", "符号": "FG1", "幅_mm": 120},
        "S0 0-3", "6-1", "先読み", "別図にある候補", "DETAIL", [1, 2, 3, 4], [],
    )
    args = (truth, roles, base, lists, symbols, supports, raw)
    before = s6_stage.run_stage(*args, shelves=[shelf])
    (held,) = before["梁"]
    assert held["状態"] == "仮"
    assert held["値"]["幅_mm"] == 100
    assert before["gate"][s6_stage.LENGTH] == [1, 1]
    reply = {"選んだ": held["番号"], "確認した値": {"幅_mm": 100},
             "根拠の記録": "beam-section", "根拠の位置": held["値"]["断面の根拠の位置"]}

    after = s6_stage.run_stage(*args, shelves=[shelf], answers={held["問いの番号"]: reply})
    (beam,) = after["梁"]
    assert beam["状態"] == "確定"
    saved = next(r["仮置き"] for r in after["棚"] if r["番号"] == shelf["番号"])
    assert saved["最初の読み"]["幅_mm"] == 120 and saved["後の読み"][0]["幅_mm"] == 100
    assert beam["差し替え"]["前の値"] and beam["差し替え"]["時刻"]
    assert "beam-section" in beam["頼った値"]
    assert any(q["番号"] == held["問いの番号"] and q["状態"] == "閉じた" for q in after["questions"])
    assert after["gate"][s6_stage.LENGTH] == [1, 1]
