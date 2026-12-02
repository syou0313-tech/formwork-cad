"""棚の仕分けと独立の根拠を、見かけの一致と区別する。"""
from src.services.harness_v2 import s0_intake, s8_shelves


def shelf(number, first, destination=s0_intake.SHELF_UNDECIDED, *, later=None, step="7-2", **fields):
    row = s0_intake.shelf_record(number, "拾った値", first, "S0 0-11", step,
                                 "順番待ち", "試験の入力", "P1", None, [])
    row["仮置き"].update({"行き先": destination, "後の読み": later, **fields})
    return row


def test_shelf_routes_missing_and_deferred_items_without_erasing_origin():
    rows = [shelf("s1", 10, "数量に使った（7-2・部材A）"),
            shelf("s2", 10, "決まりに使った（D23）", 使用先の記録=["rule"]),
            shelf("s3", 10, "関係しない（配筋の印）"),
            shelf("s4", 10, "参考として残した（他の図の値）"),
            shelf("s5", 10),
            shelf("s6", 10, "後回し（読み直し待ち）")]
    rule = {**reading("rule", "4-2", 10), "頼った値": ["s2"]}
    result = s8_shelves.classify_shelves(rows, source_records=[rule])
    assert result["records"][1]["値"]["決まりの使用先"] == [{"手": "4-2", "記録番号": "rule"}]
    assert result["counts"] == {
        "数量に使った": 0, "決まりに使った": 1, "関係しない": 1,
        "参考として残した": 1, "後回し": 3,
    }
    assert [r["値"]["参考の理由"] for r in result["records"][-3:]] == ["他の図の値", None, None]
    assert result["records"][-1]["値"]["保留の理由"] == "読み直し待ち"
    assert result["records"][-1]["仮置き"]["前の行き先"] == "後回し（読み直し待ち）"
    assert rows[4]["仮置き"]["行き先"] == s0_intake.SHELF_UNDECIDED
    assert result["records"][0]["状態"] == "仮"


def test_shelf_comparison_handles_existing_summary_shapes_and_uses_i6():
    rows = [shelf("a", {"符号": ["A"]}, later={"一致した符号": ["A"], "食い違う符号": []}),
            shelf("b", {"符号": ["A"]}, later={"一致した符号": [], "食い違う符号": ["B"]}),
            shelf("c", {"文字": []}, later={"一致した文字の数": 2}),
            shelf("d", 0, later=1)]
    result = s8_shelves.classify_shelves(rows)
    assert len(result["questions"]) == 2
    assert result["records"][1]["値"]["最初の読み"] == {"符号": ["A"]}
    assert result["records"][1]["値"]["後の読み"]["食い違う符号"] == ["B"]
    assert result["questions"][0]["入力の型"] == "I6"
    assert result["questions"][0]["宛て"] == "管理"
    assert result["records"][3]["値"]["影響"].startswith("未測定")


def reading(number, step, value, *, page="P1", source="文字", strength="設計書・図面",
            box=(0, 0, 10, 10), object_id=None, state="確定", contacts=()):
    row = s0_intake.make_record(
        number, "取り合いの寸法", {"寸法_mm": value}, state, source, ["D16", "D73"],
        "試験の入力", page=page, bbox_mm=box,
    )
    return {**row, "段": f"S{step[0]}", "手": step, "照合対象": object_id,
            "根拠の種類": strength, "辺ごとの接する物": list(contacts)}


def test_same_read_twice_counted_once_vs_independent_measurement_or_figure():
    a = reading("a", "5-3", 100)
    b = reading("b", "6-2", 100)
    once = s8_shelves.compare_readings([a, b])["records"][0]
    assert once["値"]["独立した根拠の数"] == 1
    assert once["状態"] == "仮"
    independent = s8_shelves.compare_readings([a, {**b, "出どころ": "線"}])["records"][0]
    assert independent["値"]["独立した根拠の数"] == 2
    assert independent["状態"] == "確定"
    different_figures = s8_shelves.compare_readings([
        {**a, "照合対象": "joint"}, reading("c", "6-2", 100, page="P2", object_id="joint"),
    ])["records"][0]
    assert different_figures["値"]["独立した根拠の数"] == 2
    assert different_figures["頼った値"] == ["a", "c"]


def test_conflicts_rank_evidence_and_keep_ties_and_positions_for_review():
    a = reading("a", "5-3", 100)
    b = reading("b", "6-2", 120, strength="試験・計算")
    c = reading("c", "6-3", 130, box=None)
    chosen = s8_shelves.compare_readings([a, b, c])
    assert chosen["records"][0]["値"]["採った番号"] == ["b"]
    assert chosen["records"][0]["値"]["候補"] == {"a": a["値"], "b": b["値"]}
    assert chosen["review_rows"][0]["頼った値"] == ["c"]
    tied = s8_shelves.compare_readings([a, {**b, "根拠の種類": "設計書・図面"}])
    assert tied["records"][0]["値"]["採った番号"] == []
    assert tied["questions"][0]["入力の型"] == "I6"


def test_shared_edge_does_not_make_distinct_faces_duplicates():
    edge1 = {"辺": [[0, 0], [10, 0]], "接する物": "地盤", "部材の番号": "m", "面の番号": "f1"}
    edge2 = {**edge1, "辺": [[10, 0], [0, 0]], "接する物": "小口"}
    a = reading("a", "5-3", 100, contacts=[edge1])
    b = reading("b", "6-2", 100, contacts=[edge2, {**edge1, "面の番号": "f2"}])
    checked = s8_shelves.compare_readings([a, b])
    duplicates = [r for r in checked["records"] if r["対象"] == "二重に拾った面"]
    assert len(duplicates) == 1
    assert duplicates[0]["値"]["面の番号"] == "f1"
    assert duplicates[0]["頼った値"] == ["a", "b"]
    assert duplicates[0]["状態"] == "仮"


def test_one_hand_keeps_its_record_and_normalizes_shelf_hand_label():
    a = reading("a", "5-3", 100)
    b = reading("b", "5-3", 100)
    b["仮置き"] = {"読んだ段と手": "S5 5-3", "最初の読み": 100}
    compared = s8_shelves.compare_readings([a, b])
    assert len(compared["records"]) == 1
    assert compared["records"][0]["値"]["結果"] == "一つの手で拾った"
    assert compared["records"][0]["頼った値"] == ["a", "b"]


def test_support_shelf_summary_compares_only_the_read_fields():
    first = {"図": "fig", "通り": {"X": "A", "Y": "B"}, "片寄り_mm": [0, 0]}
    rows = [
        shelf("agreed", first, "決まりに使った（D67）",
              later=[{"記録": "support-1", "片寄り_mm": [0, 0]}], step="5-3"),
        shelf("conflict", first, "後回し（支えと照合）",
              later=[{"記録": "support-2", "片寄り_mm": [10, 0]}], step="5-3"),
    ]
    result = s8_shelves.classify_shelves(rows)
    assert [r["値"]["食い違い"] for r in result["records"]] == [False, True]
    assert result["records"][0]["頼った値"] == ["agreed", "support-1"]
    assert result["records"][1]["頼った値"] == ["conflict", "support-2"]
    assert len(result["questions"]) == 1


def test_shape_shelf_summary_resolves_the_actual_hand_and_member():
    first = {"図": "fig", "符号": "T1", "幅_mm": 300, "厚さ_mm": 180}
    member = {**reading("shape", "6-7", 300), "頼った値": ["same"]}
    inputs = [
        shelf("same", first, "数量に使った（S6）", step="S6 6-10",
              later=[{"記録": "shape", "幅_mm": 300}], 使用先の記録=["shape"]),
        shelf("changed", first, step="6-10", later=[{"記録": "shape", "幅_mm": 280}]),
        shelf("empty", first, step="6-10", later=[]),
    ]
    result = s8_shelves.classify_shelves(inputs, source_records=[member])
    same, changed, empty = result["records"]
    assert [r["値"]["食い違い"] for r in (same, changed, empty)] == [False, True, False]
    assert same["値"]["数量の使用先"] == [{"手": "6-7", "部材の番号": "shape"}]
    assert same["値"]["行き先の内訳"] == "6-7・shape"
    assert same["頼った値"] == ["same", "shape"]
    assert result["questions"][0]["頼った値"] == ["changed", "shape"]
    assert len(result["questions"]) == 1


def test_unresolved_shelf_member_is_held_with_original_number():
    row = shelf("s", {"幅_mm": 300}, "数量に使った（S6）", step="6-10",
                later=[{"記録": "missing", "幅_mm": 300}])
    result = s8_shelves.classify_shelves([row])
    assert result["counts"]["参考として残した"] == 0
    assert result["counts"]["後回し"] == 1
    assert result["records"][0]["値"]["保留の理由"] == "数量に使った手と部材を確認できない"
    assert result["records"][0]["頼った値"] == ["s", "missing"]


def test_joint_compares_shared_measurement_across_member_targets():
    column = {**reading("column", "5-3", 300), "対象": "交点の支え", "出どころ": "線",
              "照合値": {"取り合い幅_mm": 300, "柱幅_mm": 500}}
    wall = {**reading("wall", "6-7", 300, box=(2, 2, 12, 12)), "対象": "壁の形",
            "照合値": {"取り合い幅_mm": 300, "壁厚_mm": 180}}
    for row in (column, wall):
        row["値"].update({"図": "fig", "取り合いの位置_mm": [100, 200]})
    unrelated = {**wall, "番号": "other", "値": {**wall["値"], "取り合いの位置_mm": [200, 200]}}

    result = s8_shelves.compare_readings([column, wall, unrelated])
    shared = next(r for r in result["records"] if r["頼った値"] == ["column", "wall"])
    assert shared["状態"] == "確定"
    assert shared["値"]["候補"] == {"column": {"取り合い幅_mm": 300}, "wall": {"取り合い幅_mm": 300}}
    assert not result["questions"]

    wall["照合値"]["取り合い幅_mm"] = 280
    conflict = s8_shelves.compare_readings([column, wall])
    assert len(conflict["questions"]) == 1
    assert conflict["questions"][0]["頼った値"] == ["column", "wall"]


def test_only_measurements_shared_by_distinct_hands_are_compared():
    rows = [
        {**reading("column", "5-3", 300, object_id="joint", source="線"), "照合値": {"幅_mm": 300}},
        {**reading("wall", "6-7", 300, object_id="joint"), "照合値": {"幅_mm": 300, "長さ_mm": 400}},
        {**reading("dimension", "6-9", 400, object_id="joint", source="線"), "照合値": {"長さ_mm": 400}},
        {**reading("base", "5-6", 500, object_id="joint"), "照合値": {"せい_mm": 500}},
    ]
    result = s8_shelves.compare_readings(rows)
    by_measurement = {tuple(r["値"].get("照合した欄", ())): r["頼った値"] for r in result["records"]}
    assert by_measurement == {("幅_mm",): ["column", "wall"], ("長さ_mm",): ["wall", "dimension"], (): ["base"]}
    assert not result["questions"]


def test_floor_height_contacts_use_the_original_floor_and_unlocated_edges_are_counted():
    edge = [[0, 0], [10, 0]]
    floor = {**reading("floor", "6-5", 100, contacts=[{"辺": edge, "面": "側面3", "接する物": "小口"}]),
             "対象": "床の範囲"}
    height = {**reading("height", "7-4", 100), "対象": "区画の床の高さ",
              "値": {"区画": "floor"}, "頼った値": ["floor"]}
    floor_edge = {**reading("height-edge", "7-4", 100, contacts=[
        {"辺": list(reversed(edge)), "接する物": "小口"},
        {"辺": [[0, 10], [10, 10]], "接する物": "小口"},
        {"辺": [[0, 20], [10, 20]], "接する物": "不明"},
    ]), "対象": "床の辺の高さ", "値": {"両側の区画": ["height"]}, "頼った値": ["height"]}

    result = s8_shelves.compare_readings([floor, floor_edge], source_records=[height])
    duplicate, = [r for r in result["records"] if r["対象"] == "二重に拾った面"]
    assert duplicate["値"]["部材の番号"] == "floor"
    assert duplicate["値"]["面の番号"] == "側面3"
    assert duplicate["頼った値"] == ["floor", "height-edge", "height"]
    unresolved = [r for r in result["review_rows"] if r["対象"] == "面の照合先が不明"]
    assert [r["値"]["辺の順番"] for r in unresolved] == [2, 3]
    assert all(r["頼った値"] == ["height-edge", "height", "floor"] for r in unresolved)


def test_saved_wall_end_and_original_column_face_are_compared_before_clipping():
    outline = ((0, 0), (100, 0), (100, 50), (0, 50))
    shared = {"図": "fig", "棟": "B", "床の階": "1F"}
    column = {**reading("column", "5-3", 500, source="線"), "対象": "交点の支え",
              "値": {**shared, "種類": "柱", "図面の外周_mm": outline}}
    raw = {**reading("wall-raw", "4-7", 20, source="線"),
           "値": {**shared, "種類": "壁", "線の端_mm": [[[102, 10], [200, 10]], [[102, 30], [200, 30]]]}}
    wall = {**reading("wall", "6-7", 20, contacts=[
        {"辺": [[100, 10], [100, 30]], "面": "側面4", "接する物": "column-shape"},
    ]), "対象": "壁の形", "値": {**shared, "厚さ_mm": 20}, "頼った値": ["wall-raw", "column-shape"]}
    result = s8_shelves.compare_readings(
        [column, wall], source_records=[raw], aliases={"column-shape": ("column", "支え")},
    )
    joint, = [r for r in result["records"] if r["値"].get("照合した欄") == ["取り合い面の位置_mm"]]
    assert joint["値"]["候補"] == {"column": {"取り合い面の位置_mm": 100},
                                  "wall-raw": {"取り合い面の位置_mm": 102}}
    assert joint["頼った値"] == ["column", "wall-raw", "wall", "column-shape"]
    assert joint["値"]["食い違い"] is True
    assert len(result["questions"]) == 1


def test_claimed_shelf_use_needs_both_a_confirmed_consumer_and_its_reference():
    first = {"幅_mm": 300}
    original = shelf("s", first, "数量に使った（S6）", step="6-7",
                     later=[{"記録": "member", **first}], 使用先の記録=["member"])
    member = reading("member", "6-7", 300)
    for candidate in (member, {**member, "状態": "仮", "頼った値": ["s"]}):
        checked, = s8_shelves.classify_shelves([original], source_records=[candidate])["records"]
        assert checked["値"]["行き先"] == "後回し"
        assert "数量の使用先" not in checked["値"]


def test_partial_height_edge_resolves_original_floor_face():
    original = {"辺": [[0, 0], [10, 0]], "面の番号": "side", "接する物": "小口"}
    floor = {**reading("floor", "6-5", 100, contacts=[original]), "対象": "床の範囲"}
    height = {**reading("height", "7-2", 100), "対象": "区画の床の高さ",
              "値": {"区画": "floor"}, "頼った値": ["floor"]}
    partial = {**original, "辺": [[2, 0], [4, 0]], "面の番号": None}
    edge = {**reading("edge", "7-4", 100, contacts=[partial]), "対象": "床の辺の高さ",
            "値": {"両側の区画": ["height"]}}
    cases = s8_shelves.compare_readings([floor, edge], source_records=[height])["records"]
    duplicate, = [r for r in cases if r["対象"] == "二重に拾った面"]
    assert duplicate["値"]["面の番号"] == "side"
    assert set(duplicate["頼った値"]) == {"floor", "edge", "height"}


def test_drawing_line_and_text_have_equal_strength_when_position_is_known():
    line = reading("line", "5-3", 100, source="線", strength=None)
    text = reading("text", "6-2", 120, strength=None)
    result = s8_shelves.compare_readings([line, text])
    assert result["records"][0]["値"]["採った番号"] == []
    assert result["questions"][0]["入力の型"] == "I6"


def test_one_hand_does_not_mark_a_provisional_source_confirmed():
    observation = reading("held", "6-2", 100, state="仮")
    checked, = s8_shelves.compare_readings([observation])["records"]
    assert checked["状態"] == "仮"
    assert checked["頼った値"] == ["held"]
