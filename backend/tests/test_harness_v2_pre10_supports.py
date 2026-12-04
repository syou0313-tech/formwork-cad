"""支えの輪郭、梁端の照合、種類の問いを合成した伏図で確かめる。"""

import pytest
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s5 import foundation_plan, outline

from src.services.harness_v2 import s0_intake as intake
from src.services.harness_v2 import s4_stage as symbols
from src.services.harness_v2 import s5_geometry as geometry
from src.services.harness_v2 import s5_stage as stage


def test_recovers_a_rectangular_boundary_from_extended_source_lines():
    segments = outline(10, 39, 30, 61)
    segments[0] = line(1, 39, 38, 39)
    segments[2] = line(38, 61, 1, 61)

    shapes = geometry.rectangles(list(enumerate(segments)), [])

    assert any(
        sorted(shape["原線"]) == [0, 1, 2, 3] and shape["bbox_mm"] == [10, 39, 30, 61]
        for shape in shapes
    )


def test_two_legs_without_support_evidence_do_not_open_a_support_question():
    args = foundation_plan()
    raw = args[-1][1]
    raw.segments = [line(10, 39, 30, 39), line(30, 39, 30, 61)]
    raw.words = []
    args[4]["スパン"] = []

    result = stage.run_stage(*args)

    assert not [q for q in result["questions"] if q["手"] == "5-2"]
    assert any(row["値"].get("原線") == [0, 1] for row in result["records"])


@pytest.mark.parametrize("missing", ["断面", "両端"])
def test_unknown_rectangle_is_queried_before_adoption_checks(missing):
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    if missing == "断面":
        args[3]["断面"] = []
    else:
        args[4]["スパン"] = []
    requests = []

    def judge(request):
        requests.append(request)
        return {"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "輪郭の内側"}

    result = stage.run_stage(*args, judge=judge)
    row = next(row for row in result["支え"] if row["値"].get("芯_mm") == (200, 500))

    assert any(request["型"] == "Q8" and "文字甲" in request["周辺の文字"] for request in requests)
    assert row["状態"] == "不明" and row["値"]["種類"] is None
    assert any(q["番号"] == row["問いの番号"]
               for group in result["questions"] for q in group.get("項目", [group]))


def test_unknown_type_on_a_matching_outline_does_not_mean_no_outline():
    args = foundation_plan()
    args[-1][1].words.pop(0)

    result = stage.run_stage(*args)
    (joined,) = result["梁"]

    assert joined["値"]["端ごとの確認待ち"] == {"始端": "種類か位置が未確定", "終端": None}
    assert len(joined["値"]["端の候補"]["始端"]) == 1
    assert joined["値"]["支えの面_mm"] is None


def test_distinguishes_short_side_from_closed_non_rectangular_outline():
    segments = outline(0, 0, 10, 0.5) + [
        line(20, 0, 30, 0),
        line(30, 0, 25, 10),
        line(25, 10, 20, 0),
    ]
    incomplete = []

    assert geometry.rectangles(list(enumerate(segments)), [], incomplete=incomplete) == []
    assert {tuple(sorted(row["原線"])): row["理由"] for row in incomplete} == {
        (0, 1, 2, 3): "最小辺に届かない",
        (4, 5, 6): "閉じているが四角ではない",
    }


def test_tolerance_does_not_turn_a_nearby_outline_into_a_contact():
    rails = [[(51, 4), (120, 4)], [(51, 8), (120, 8)]]
    support = [(0, 0), (30, 0), (30, 12), (0, 12)]

    assert geometry.end_face(rails, support, 0) is None
    assert geometry.end_face(rails, support, 0, tolerance=21) == [(30, 4), (30, 8)]


def test_failed_post_query_check_keeps_response_without_adopting_support_type():
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    args[4]["スパン"][0]["状態"] = "仮"

    result = stage.run_stage(
        *args,
        judge=lambda _: {"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "輪郭"},
    )
    row = next(row for row in result["支え"] if row["値"].get("芯_mm") == (200, 500))

    assert row["AI の試行"][0]["答え"]["種類"] == "独立基礎"
    assert row["状態"] == "不明" and row["値"]["種類"] is None
    assert any(q["番号"] == row["問いの番号"] and q["状態"] == "開いている" for q in result["questions"])


def test_missing_beam_rails_are_reported_on_each_end_before_outline_search():
    args = foundation_plan()
    args[4]["スパン"][0]["値"].pop("線の端_mm")

    result = stage.run_stage(*args)
    (joined,) = result["梁"]

    assert joined["値"]["端ごとの確認待ち"] == {
        "始端": "実寸の梁の線が未確定",
        "終端": "実寸の梁の線が未確定",
    }
    assert joined["値"]["支えの面_mm"] is None


def test_dash_fragments_do_not_produce_spans_that_end_inside_the_same_stroke():
    args = fixture()
    raw = args[-1][1]
    raw.segments = [
        line(start, y, start + 3, y)
        for y in (45, 55)
        for start in range(16, 46, 6)
    ]

    assert set(intake.fragment_dash_patterns(raw.segments)) == set(range(len(raw.segments)))
    result = symbols.run_stage(*args)

    joined = [row for row in result["records"] if row["対象"] == "伏図の破線"]
    assert {tuple(row["値"]["原線"]) for row in joined} == {tuple(range(5)), tuple(range(5, 10))}
    for row in result["スパン"]:
        for rail in row["値"].get("線の端_mm", ()):
            assert [p[0] for p in rail] == [16, 43]


def test_column_proof_references_the_original_strokes_used_for_its_faces():
    args = fixture()
    raw = args[-1][1]
    raw.words = [mark("C1", 20, 50)]
    raw.segments = [line(1, 1, 3, 1), *outline(10, 39, 30, 61)]
    args[3]["断面"] = [{
        "番号": "柱断面",
        "状態": "確定",
        "値": {
            "符号": "C1",
            "部材の種類": "柱",
            "階": "基礎",
            "断面": {"幅_mm": 20, "せい_mm": 22},
        },
    }]

    result = symbols.run_stage(*args)
    (proof,) = [row for row in result["records"] if row["対象"] == "柱の輪郭の根拠"]

    assert proof["状態"] == "確定"
    assert "柱断面" in proof["頼った値"]
    assert set(proof["値"].get("原線", ())) == {1, 2, 3, 4}


def test_overlapping_edges_keep_all_original_strokes_on_the_recovered_face():
    segments = [
        line(0, 0, 7, 0), line(3, 0, 10, 0), line(10, 0, 10, 10),
        line(10, 10, 0, 10), line(0, 10, 0, 0),
    ]
    shape, = geometry.rectangles(list(enumerate(segments)), [])

    assert shape["原線"] == [0, 1, 2, 3, 4]


def test_unreadable_fill_preserves_its_source():
    incomplete = []
    assert geometry.rectangles([], [(9, "gray", [(0, 0), (10, 0), (5, 10)])],
                               incomplete=incomplete) == []
    row, = incomplete
    assert row["理由"] == "塗りの輪郭を四角と判定できない"
    assert row["塗り"] == [{"番号": 9, "色": "gray"}]


@pytest.mark.parametrize(("start", "rails", "reason"), [
    (None, [[(30, 35), (90, 35)], [(30, 45), (90, 45)]], "梁の二本線が同じ支え面に合わない"),
    (None, [[(60, 45), (90, 45)], [(60, 55), (90, 55)]], "梁の端から支えの輪郭まで許容距離を超える"),
    ((52, 35, 68, 65), [[(62, 45), (90, 45)], [(62, 55), (90, 55)]], "交点探索の範囲外にある"),
])
def test_end_diagnostics_separate_face_distance_and_search_boundary(start, rails, reason):
    args = foundation_plan()
    if start:
        args[-1][1].segments = outline(*start)
    args[4]["スパン"][0]["値"]["線の端_mm"] = [[(x * 10, y * 10) for x, y in rail] for rail in rails]
    result = stage.run_stage(*args, grid_reach_mm=310)
    joined, = result["梁"]

    assert joined["値"]["端ごとの確認待ち"]["始端"] == reason
    assert joined["値"]["支えの面_mm"] is None


def test_support_questions_bundle_by_page_and_reason_and_preserve_each_answer():
    args = foundation_plan()
    args[-1][1].words = []
    first = stage.run_stage(*args)
    grouped, = [q for q in first["questions"] if q["理由"] == "四角の種類を決められない"]
    left, right = grouped["項目"]
    assert left["差し替える記録"] and right["差し替える記録"]
    next_run = stage.run_stage(*args, answers={left["番号"]: {"選んだ": "独立基礎"}})

    assert next_run["支え"][0]["値"]["種類"] == "独立基礎"
    assert next_run["支え"][1]["値"]["種類"] is None
    replay, = next_run["流し直し"]
    assert left["差し替える記録"][0] in replay["流し直す記録"]
    assert right["差し替える記録"][0] not in replay["流し直す記録"]


def test_q8_rejection_after_foundation_order_preserves_the_answer_and_clears_kind():
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    job = {"図": "plan", "棟": None, "床の階": "基礎", "頁": "test"}
    pile = stage.record("unconfirmed-pile", "交点の支え", {
        **job, "種類": "杭", "外周_mm": [(150, 450), (250, 450), (250, 550), (150, 550)],
    }, "仮", "線", "杭が未確定", job)
    result = stage.run_stage(
        *args, foundation_members=[pile],
        judge=lambda _: {"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "輪郭"},
    )
    row = next(row for row in result["支え"] if row["値"].get("芯_mm") == (200, 500))

    assert row["AI の答え"]["種類"] == "独立基礎"
    assert row["状態"] == "不明" and row["値"]["種類"] is None
    assert not any(item["値"].get("種類") == "独立基礎" and row["番号"] in item["頼った値"]
                   for item in result["基礎"])


def test_open_outline_with_a_matching_section_is_kept_as_a_question():
    args = foundation_plan()
    args[-1][1].segments = outline(10, 39, 30, 61)[:3]
    args[-1][1].words = []
    args[4]["スパン"] = []
    result = stage.run_stage(*args)

    contour, = [r for r in result["支え"] if r["対象"] == "支えの輪郭の観測"]
    assert contour["理由"] == "輪郭が閉じない"
    assert "section" in contour["頼った値"]
    assert any(q["番号"] == contour["問いの番号"] for q in result["questions"])


def test_existing_closed_support_does_not_split_into_extra_supports_at_crossings():
    segments = outline(10, 39, 30, 61) + outline(19, 20, 35, 85)
    shapes = geometry.rectangles(list(enumerate(segments)), [])

    assert sorted(row["bbox_mm"] for row in shapes) == [[10, 39, 30, 61], [19, 20, 35, 85]]


def test_q8_does_not_close_if_the_final_join_has_a_competing_unconfirmed_face():
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    args[-1][1].segments += outline(99, 20, 115, 85)

    def judge(request):
        return {"種類": "独立基礎", "近くの文字": " ".join(request["周辺の文字"]), "根拠": "輪郭"}

    result = stage.run_stage(*args, judge=judge)
    row = next(r for r in result["支え"] if r["値"].get("芯_mm") == (200, 500))

    assert row["状態"] == "不明" and row["値"]["種類"] is None
    assert row["AI の問い"]["状態"] == "人の確認待ち"
    assert result["梁"][0]["状態"] != "確定"


def test_diagonal_beam_is_cut_at_the_actual_contacts_of_both_rails():
    from src.services.harness_v2 import s4_geometry

    footprint = [(0, 0), (200, 0), (200, 200), (0, 200)]
    spans = s4_geometry.find_spans(
        [line(-1000, -850, 1000, 1150), line(-1000, -810, 1000, 1190)],
        {}, [{"番号": "column", "bbox_mm": [0, 0, 200, 200], "外周_mm": footprint}],
    )
    first, last = spans
    assert first["支えの記録"] == last["支えの記録"] == ["column"]
    assert geometry.end_face(first["線の端_mm"], footprint, 1)
    assert geometry.end_face(last["線の端_mm"], footprint, 0)


def test_support_stage_keeps_the_faces_and_original_strokes_from_symbol_stage():
    truth, roles, base, sections, pages = fixture()
    base["図の土台"]["渡す図"]["plan"].update({
        "縮尺_mm_per_紙pt": 10,
        "通り芯_mm": {"X": {"X1": 200, "X2": 1000}, "Y": {"Y1": 500, "Y2": 1000}},
    })
    pages[1].words = [mark("C1", 20, 50)]
    pages[1].segments = [line(1, 1, 3, 1), *outline(10, 39, 30, 61)]
    sections["断面"] = [{
        "番号": "column-section", "状態": "確定",
        "値": {"符号": "C1", "部材の種類": "柱", "階": "基礎",
              "断面": {"幅_mm": 200, "せい_mm": 220}},
    }]
    symbol_result = symbols.run_stage(truth, roles, base, sections, pages)
    result = stage.run_stage(truth, roles, base, sections, symbol_result, pages)
    row, = [r for r in result["支え"] if r["値"].get("符号段の柱面")]

    assert row["値"]["原線"] == [1, 2, 3, 4]
    assert {n for face in row["値"]["面の根拠"] for n in face["原線"]} == {1, 2, 3, 4}
    assert set(row["値"]["符号段の柱面"]).issubset(row["頼った値"])
    assert row["状態"] == "仮" and row["値"]["種類"] == "柱"


def test_beam_end_near_an_open_outline_keeps_the_contour_reference():
    args = foundation_plan()
    args[-1][1].segments = outline(10, 39, 30, 61)[:3] + outline(90, 39, 110, 61)
    args[4]["スパン"][0]["値"]["線の端_mm"] = [[(300, y), (1000, y)] for y in (450, 550)]
    result = stage.run_stage(*args)
    beam, = result["梁"]
    contour, = [r for r in result["支え"] if r["対象"] == "支えの輪郭の観測"]
    assert beam["値"]["端ごとの確認待ち"]["始端"] == "端の近くの輪郭が未確定"
    assert contour["番号"] in beam["値"]["端の周りの輪郭の記録"]["始端"]
    assert beam["値"]["両端の支え"]["始端"] is None


def test_q8_waits_if_a_beam_cannot_follow_the_foundation_order():
    args = foundation_plan()
    args[-1][1].words[0] = mark("文字甲", 20, 50)
    job = {"図": "plan", "棟": None, "床の階": "基礎", "頁": "test"}
    pile = stage.record("middle-pile", "交点の支え", {
        **job, "種類": "杭", "外周_mm": [(450, 450), (550, 450), (550, 550), (450, 550)],
    }, "仮", "線", "杭が未確定", job)
    result = stage.run_stage(
        *args, foundation_members=[pile],
        judge=lambda _: {"種類": "独立基礎", "近くの文字": "文字甲", "根拠": "輪郭"},
    )
    row = next(r for r in result["支え"] if r["値"].get("芯_mm") == (200, 500))

    assert row["AI の問い"]["状態"] == "人の確認待ち"
    assert row["値"]["種類"] is None
    assert result["梁"][0]["状態"] != "確定"


def test_a_recovered_outline_does_not_reassign_the_existing_support_question():
    args = foundation_plan()
    args[-1][1].words[1] = mark("文字甲", 100, 50)
    before = stage.run_stage(*args)
    old = next(r for r in before["支え"] if r["値"].get("芯_mm") == (1000, 500))
    recovered = outline(50, 39, 70, 61)
    recovered[0] = line(45, 39, 75, 39)
    recovered[2] = line(75, 61, 45, 61)
    args[-1][1].segments += recovered
    after = stage.run_stage(*args)
    same = next(r for r in after["支え"] if r["値"].get("芯_mm") == (1000, 500))
    assert same["問いの番号"] == old["問いの番号"]
    assert any(r["値"].get("芯_mm") == (600, 500) for r in after["支え"])
