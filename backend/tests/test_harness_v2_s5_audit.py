"""支えの段の監査で見つかった境界条件を再現する。"""

from test_harness_v2_s5 import foundation_plan

from src.services.harness_v2 import s5_geometry as geometry
from src.services.harness_v2 import s5_stage as stage


def test_audit_15_a_small_unwritten_offset_remains_provisional():
    shape = geometry.rectangle([(10, 40), (30, 40), (30, 62), (10, 62)])
    crossing = {"位置_mm": (15, 50.5)}
    dimensions = [{"軸": "X", "端_mm": [(15, 40), (20, 40)], "寸法_mm": 5, "記録": "x"}]
    value, state, _, _ = stage.column_position(shape, crossing, dimensions)
    assert state == "仮"
    assert value["片寄りの出どころ"] == {"X": "文字", "Y": "線"}


def test_audit_17_cannot_close_the_beam_with_a_chord_across_a_corner():
    rails = [[(8, 4), (40, 20)], [(8, 9), (40, 25)]]
    assert geometry.end_face(rails, [(0, 0), (20, 0), (20, 12), (0, 12)], 0) is None


def test_audit_19_central_segment_is_recomputed_against_the_support_faces():
    args = foundation_plan()
    args[4]["スパン"][0]["値"]["端部・中央の長さ"] = {
        "端部": {"幅_mm": 100, "せい_mm": 200},
        "中央": {"幅_mm": 100, "せい_mm": 150},
        "端部の長さ_mm": 150,
        "中央の長さ_mm": 500,
        "内法の長さ_mm": 800,
        "確かめ": "通った",
    }
    result = stage.run_stage(*args)
    beam = result["梁"][0]["値"]
    assert beam["内法の長さ_mm"] == 600
    assert beam["端部・中央の長さ"]["中央の長さ_mm"] == 300
    assert beam["端部・中央の長さ"]["内法の長さ_mm"] == 600


def test_audit_21_carries_completed_manual_pick_as_its_own_record():
    args = foundation_plan()
    picked = args[4]["スパン"][0]
    picked.update(状態="手拾い", 値={"数量": 2, "単位": "㎡"})
    picked["手拾いの証明"] = {
        "場所": {"切り出し": {"画像": "test.png"}, "通り": ["X1", "Y1"]},
        "手": "4-5",
        "試した道": ["線なし", "代替なし", "人の入力"],
        "問いと答え": {"番号": "q", "答え": "2"},
    }
    result = stage.run_stage(*args)
    assert result["gate"]["手拾い"] == 1
    assert result["gate"][stage.EXIT] == [0, 0]
    assert any(row["番号"] == picked["番号"] for row in result["records"])


def test_audit_22_gate_remeasures_length_from_the_saved_faces():
    result = stage.run_stage(*foundation_plan())
    beam = result["梁"][0]
    beam["値"]["内法の長さ_mm"] = 6000
    gate, facts = stage.exit_gate([beam], result["records"], [], {})
    assert gate[stage.EXIT] == [0, 1]
    assert any(fact["行"] == beam["番号"] for fact in facts)


def test_audit_23_rejected_answer_cannot_confirm_the_remaining_candidates():
    args = foundation_plan()
    result = stage.run_stage(*args)
    first, second = result["支え"]
    alternative = {**first, "番号": "alternative", "状態": "仮"}
    candidates = geometry.nearby_index([first, alternative, second])
    beam = args[4]["スパン"][0]
    _, inquiry = stage._join_beam(beam, candidates, {}, {})
    joined, inquiry = stage._join_beam(
        beam, candidates, {}, {inquiry["番号"]: {"始端": "alternative", "終端": second["番号"]}}
    )
    assert joined["状態"] == "仮"
    assert joined["値"]["内法の長さ_mm"] is None
    assert inquiry["状態"] == "開いている"


def test_audit_11_keeps_open_contour_evidence():
    args = foundation_plan()
    raw = args[-1][1]
    raw.segments.pop(3)
    result = stage.run_stage(*args)
    open_rows = [
        row for row in result["支え"] if row["値"].get("輪郭が閉じない")
    ]
    assert open_rows[0]["値"]["原線"] == [0, 1, 2]
    assert open_rows[0]["状態"] == "不明"
    assert open_rows[0]["問いの番号"]


def test_audit_12_inclined_grid_intersection_uses_same_building_coordinates():
    from src.services.harness_v2 import s2_foundation as foundation

    args = foundation_plan()
    basis = args[2]["図の土台"]["渡す図"]["plan"]
    basis["斜めの通り芯"] = [{"名前": "D1", "端_mm": [[0, 200], [1000, 800]], "記録番号": "diagonal"}]
    crossings = foundation.support_grid(basis)
    (crossing,) = [r for r in crossings if r["通り"] == {"X": "X1", "斜め": "D1"}]
    assert crossing["位置_mm"] == (200, 320)
    assert crossing["位置_紙pt"] == (20, 32)
    assert crossing["頼った値"] == ["diagonal"]


def test_audit_14_q8_is_reopened_when_its_other_support_is_held_by_shelf():
    from test_harness_v2_s4 import mark
    from src.services.harness_v2 import s0_intake as s0

    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    saved = s0.shelf_record(
        "shelf", "支え", {"図": "plan", "通り": {"X": "X2", "Y": "Y1"}, "種類": "杭"},
        "S0 0-3", "5-1", "比較", "別図", "p2", [1, 2, 3, 4], [],
    )
    result = stage.run_stage(
        *args, shelves=[saved],
        judge=lambda _: {"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "外周"},
    )
    support = result["支え"][0]
    assert support["状態"] != "確定"
    assert support["AI の問い"]["状態"] == "人の確認待ち"


def test_audit_16_only_verified_foundation_predecessors_keep_their_faces():
    args = foundation_plan()
    pile = stage.record(
        "pile", "基礎の平面形",
        {"種類": "杭", "図": "plan", "床の階": "基礎",
         "外周_mm": [(150, 440), (250, 440), (250, 560), (150, 560)]},
        "仮", "線", "形が未確定", {"頁": "S-TEST"},
    )
    result = stage.run_stage(*args, foundation_members=[pile])
    (beam,) = result["梁"]
    assert beam["状態"] == "仮"
    assert beam["値"]["支えの面_mm"] is None
    assert beam["値"]["両端の支え"] == {"始端": None, "終端": None}


def test_audit_20_same_source_does_not_independently_confirm_the_shelf():
    from src.services.harness_v2 import s0_intake as s0

    args = foundation_plan()
    shelf = s0.shelf_record(
        "shelf", "先に見た支え", {"図": "plan", "通り": {"X": "X1", "Y": "Y1"}, "種類": "独立基礎"},
        "S0 0-3", "5-1", "比較する", "同じ図", "S-TEST", [1, 2, 3, 4], [],
    )
    result = stage.run_stage(*args, shelves=[shelf])
    saved = result["棚"][0]["仮置き"]
    assert saved["出どころが別か"] is False
    assert not saved["行き先"].startswith("決まりに使った")


def test_audit_24_keeps_outside_grid_search_with_limits_and_source():
    args = foundation_plan()
    result = stage.run_stage(*args, grid_reach_mm=2, min_side_mm=1)
    assert result["支え"]
    args[2]["図の土台"]["渡す図"]["plan"]["通り芯_mm"]["Y"] = {"Y1": 900, "Y2": 1000}
    args[2]["図の土台"]["渡す図"]["plan"].pop("交点")
    result = stage.run_stage(*args, grid_reach_mm=2, min_side_mm=1)
    rows = [r for r in result["records"] if r["対象"] == "支えの交点探索の候補外"]
    assert rows[0]["値"]["原線"] == [0, 1, 2, 3]
    assert rows[0]["値"]["交点探索の上限_mm"] == 2
    assert dict(result["gate"]["後で詰める"])["交点探索の候補外"] == 2


def test_audit_6_records_ambiguous_original_line_with_all_figure_candidates():
    from test_harness_v2_s4 import fixture
    from src.services.harness_v2 import s4_stage

    truth, roles, base, lists_result, pages = fixture()
    truth["pages"][0]["figures"][0]["number"] = "plan-f1"
    truth["pages"][0]["figures"].append({"number": "other-f2", "bbox_pt": [0, 0, 119, 109]})
    roles["pages"][0]["図"][0]["s0"] = "plan-f1"
    for layer in ("図", "渡す図"):
        base["図の土台"][layer]["plan-f1"] = base["図の土台"][layer].pop("plan")
    result = s4_stage.run_stage(truth, roles, base, lists_result, pages)
    rows = [row for row in result["records"] if row["対象"] == "図の所属が決まらない原線"]
    assert rows
    assert rows[0]["値"]["図の候補"] == ["other-f2", "plan-f1"]
    assert rows[0]["根拠の位置"]["紙の上の位置"]["bbox_pt"]


def test_audit_9_shared_wall_and_beam_rails_are_kept_as_competing():
    from test_harness_v2_s4 import fixture, mark
    from src.services.harness_v2 import s4_stage

    truth, roles, base, lists_result, pages = fixture()
    pages[1].words.append(mark("W1", 55, 50))
    lists_result["断面"].append({
        "番号": "wall", "状態": "確定",
        "値": {"符号": "W1", "部材の種類": "壁", "断面": {"厚さ_mm": 10}},
    })
    result = s4_stage.run_stage(truth, roles, base, lists_result, pages)
    assert result["スパン"]
    assert result["スパン"][0]["状態"] == "仮"
    assert "壁" in result["スパン"][0]["理由"]


def test_audit_10_keeps_each_comparable_partner_beyond_pair_search_width():
    from test_harness_v2_s4 import line
    from src.services.harness_v2 import s4_geometry

    rejected = {}
    rails = [line(0, 0, 100, 0), line(0, 60, 100, 60), line(0, 70, 100, 70)]
    assert list(s4_geometry._pairs(rails, 50, 0.1, rejected))  # The two high rails fit.
    assert [candidate["相手"] for candidate in rejected[0]["候補"]] == [1, 2]
    assert [candidate["幅_mm"] for candidate in rejected[0]["候補"]] == [60, 70]


def test_audit_2_nearby_dimension_without_a_member_link_stays_an_open_question():
    from src.services.harness_v2 import s2_notes

    source = {
        "番号": "note", "頁": "p1", "原文": "床厚150", "範囲_紙pt": [0, 0, 10, 5],
        "近くにある寸法線": [{"線_紙pt": [0, 3, 10, 3], "寸法_mm": 150}],
    }
    answer = {"決まり": [{"原文": "床厚150", "種類": "寸法", "中身": {"単位": "mm", "値": "150"}}]}
    assert s2_notes._note_check(source, answer) == "近くの寸法線が同じ部材の面を指す根拠がない"


def test_audit_8_hand_pick_formula_and_crop_must_support_the_quantity():
    from src.services.harness_v2 import manual_quantity

    assert not manual_quantity.matches("2 × 3", 7)
    assert manual_quantity.matches("2 × 3", 6)
    assert not manual_quantity.matches("確かめた", 6)
    args = foundation_plan()
    args[-1][1].words.pop(0)
    inquiry = stage.run_stage(*args)["支え"][0]["問いの番号"]
    quantity = inquiry + "-manual"
    result = stage.run_stage(*args, answers={
        inquiry: {"選んだ": "手拾いにする"},
        quantity: {"数量": 1, "単位": "本", "根拠": {"図番": "S-TEST", "計算式": "1"}},
    })
    assert next(q for q in result["questions"] if q["番号"] == quantity)["状態"] == "開いている"


def test_audit_13_uses_the_scoped_saved_legend_and_holds_a_label_conflict():
    args = foundation_plan()
    ring = [(10, 39), (30, 39), (30, 61), (10, 61)]
    args[-1][1].fills = [((10, 39, 30, 61), "gray", ring)]
    args[2]["支えの凡例"] = [{
        "番号": "legend", "状態": "確定",
        "値": {"色": "gray", "種類": "基礎の上の台", "図": "plan"},
    }]
    result = stage.run_stage(*args)
    first = result["支え"][0]
    assert first["状態"] == "不明"
    assert {"legend", "section"} <= set(first["頼った値"])


def test_audit_18_reads_a_labelled_bearing_slab_outline_from_the_raw_plan():
    from test_harness_v2_s4 import mark
    from test_harness_v2_s5 import outline

    args = foundation_plan()
    args[-1][1].segments.extend(outline(35, 35, 85, 65))
    args[-1][1].words.append(mark("FS1", 60, 50))
    args[3]["断面"].append({
        "番号": "slab-section", "状態": "確定",
        "値": {"符号": "FS1", "部材の種類": "スラブ", "断面": {"厚さ_mm": 15}},
    })
    result = stage.run_stage(*args)
    (slab,) = [r for r in result["基礎"] if r["値"]["区分"] == "耐圧スラブ"]
    assert slab["状態"] == "確定"
    assert slab["値"]["外周_mm"]
    assert "slab-section" in slab["頼った値"]


def test_audit_4_missing_category_review_does_not_release_dependent_work():
    from src.services.harness_v2 import s4_stage

    entries = [{"床の階": "基礎"}, {"床の階": "1階", "基礎に頼る": True}]
    result = s4_stage.run_floors(entries, lambda *_: {"状態": "済"}, continuation=lambda *_: {"状態": "済"})
    assert result[0]["区分別"][0]["状態"] == "待ち"
    assert result[1]["区分別"] == []


def test_audit_5_input_can_add_a_real_symbol_and_its_drawn_section():
    from test_harness_v2_s4 import fixture, mark
    from src.services.harness_v2 import s4_stage

    args = fixture()
    args[-1][1].words = [mark("G9"), mark("10×25", 20, 75)]
    stages = s4_stage.run_stage(*args)
    row = next(row for row in stages["符号"] if row["値"]["符号"] == "G9")
    stages = s4_stage.run_stage(*args, answers={row["問いの番号"]: {
        "選んだ": "どれでもない（入力する）", "文字": "G9",
        "断面": {"幅_mm": 10, "せい_mm": 25, "原文": "10×25", "位置_紙pt": [17, 74, 23, 76]},
    }})
    row = next(row for row in stages["符号"] if row["値"]["符号"] == "G9")
    assert row["状態"] == "確定"
    section = next(r for r in stages["records"] if r["番号"] == row["値"]["断面の記録"])
    assert section["値"]["断面"] == {"幅_mm": 10, "せい_mm": 25}


def test_audit_3_only_a_measured_correction_can_release_identified_gate_cause():
    from src.services.harness_v2 import gates

    previous = {**gates.outcome({"縮尺": 1}, {}), "原因の記録": ["scale"]}
    previous["管理の問い"] = gates.management_question("q", "S5", "支え", previous)
    answers = {"q": {"選んだ": "直す", "理由": "図の縮尺を直す"}}
    records = [{"番号": "scale", "段": "S2", "頼った値": []}]
    current = gates.outcome({}, {})
    assert gates.accept_management(current, previous, answers, records=records)["状態"] == "直す待ち"
    calls = []
    resolved = gates.accept_management(current, previous, answers, records=records,
                                       remeasure=lambda stage, numbers: calls.append((stage, numbers)) or current)
    assert resolved["状態"] == "閉じた"
    assert calls == [("S2", ("scale",))]


def test_audit_7_recalculates_the_connected_chain_without_touching_other_rows():
    from src.services.harness_v2 import gates

    changed = {"番号": "support", "値": 3, "頼った値": []}
    unchanged = {"番号": "other", "値": 12, "時刻": "以前", "頼った値": []}
    saved = [
        {"番号": "floor", "値": 2, "頼った値": ["beam"]},
        {"番号": "wall", "値": 2, "頼った値": ["floor"]},
        unchanged,
        {"番号": "beam", "値": 2, "頼った値": ["support"]},
        {"番号": "support", "値": 2, "頼った値": []},
    ]
    calls = []

    def recalculate(row, records):
        calls.append(row["番号"])
        return {**row, "値": records[row["頼った値"][0]]["値"]}

    result = gates.recalculate_dependents(saved, [changed], recalculate)
    assert calls == ["beam", "floor", "wall"]
    assert result[1]["値"] == 3
    assert result[2] is unchanged


def test_audit_8_symbol_manual_answer_needs_a_real_crop_and_matching_calculation():
    from test_harness_v2_s4 import fixture
    from src.services.harness_v2 import s4_stage

    args = fixture()
    args[-1][1].words.clear()
    pending = s4_stage.run_stage(*args)
    first = next(q for q in pending["questions"] if q["手"] == "4-4")
    target = first["番号"] + "-manual"
    answers = {first["番号"]: {"選んだ": "手拾いにする"},
               target: {"数量": 2, "単位": "本", "根拠": {"図番": "S-TEST", "計算式": "1"}}}
    result = s4_stage.run_stage(*args, answers=answers, crop_image=lambda *_: "dGVzdA==")
    assert next(q for q in result["questions"] if q["番号"] == target)["状態"] == "開いている"
