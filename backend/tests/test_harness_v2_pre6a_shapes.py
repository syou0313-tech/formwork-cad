"""監査 8〜14。合成原線から形・問い・控除の引き渡しを確かめる。"""

import pytest
from shapely.geometry import Polygon

from src.services.harness_v2 import s6_geometry as geometry
from src.services.harness_v2 import s6_stage as stage
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s6 import edges, ring


def shape_job():
    _, _, base, _, _ = fixture()
    handoff = base["図の土台"]["渡す図"]["plan"]
    handoff["通り芯_mm"] = {"X": {}, "Y": {}}
    return {
        "番号": "plan", "図": "plan", "頁": "S-TEST", "頁番号": 1, "床の階": "1階",
        "土台": handoff, "紙面に戻す": lambda p: p, "図の範囲_紙pt": [0, 0, 5000, 5000],
        "頼った値": ["raw-plan"], "線": [],
    }


def beam_section(number="written-section", code="B1", width=200):
    return {"番号": number, "状態": "確定", "値": {
        "符号": code, "部材の種類": "梁", "断面": {"幅_mm": width, "せい_mm": 400},
    }}


def beam_source(**updates):
    return {
        "番号": "beam", "状態": "確定",
        "値": {"符号": "B1", "幅_mm": 200, "線の端_mm": [
            [(100, 200), (1100, 200)], [(100, 400), (1100, 400)],
        ], **updates},
        "根拠の位置": {"紙の上の位置": {"bbox_pt": [100, 200, 1100, 400]}},
        "頼った値": ["raw-rails"],
    }


def beam_supports(start=(100,), stop=(1100,)):
    result = []
    for side, positions in (("left", start), ("right", stop)):
        for i, x in enumerate(positions):
            x0, x1 = (x - 50, x) if side == "left" else (x, x + 50)
            result.append({
                "番号": f"{side}-{i}", "状態": "確定",
                "値": {"種類": "柱", "外周_mm": ring(x0, 150, x1, 450)},
            })
    return result


def beam_dimension(length):
    return [{"記録": "length-text", "原文": str(length), "寸法_mm": length,
             "端_mm": [(100, 180), (1100, 180)], "bbox_紙pt": [560, 170, 630, 180]}]


@pytest.mark.parametrize("offset, first_dimension, expected", [
    pytest.param(0, 2850, "仮", id="independent_text_disagrees"),
    pytest.param(100, 3000, "確定", id="overhang_has_dimension_chain"),
])
def test_08_outline_checks_printed_dimension_chain(offset, first_dimension, expected):
    job = shape_job()
    job["土台"]["通り芯_mm"] = {"X": {"X1": 100, "X2": 3100}, "Y": {"Y1": 100, "Y2": 4100}}
    contour = edges(ring(100 - offset, 100 - offset, 3100 + offset, 4100 + offset))
    witnesses = [
        ("x-spacing", (100, 100), (3100, 100), first_dimension),
        ("y-spacing", (100, 100), (100, 4100), 4000),
    ]
    if offset:
        witnesses += [
            ("x-left", (0, 100), (100, 100), 100), ("x-right", (3100, 100), (3200, 100), 100),
            ("y-top", (100, 0), (100, 100), 100), ("y-bottom", (100, 4100), (100, 4200), 100),
        ]
    job["寸法の根拠"] = [
        {"記録": key, "端_mm": [a, b], "寸法_mm": mm, "原文": str(mm), "bbox_紙pt": [0, 0, 50, 20]}
        for key, a, b, mm in witnesses
    ]

    row, question, _ = stage._outline(job, contour, {}, tolerance=geometry.TOLERANCE_MM)
    assert row["状態"] == expected
    assert row["値"]["外形の長さ_mm"] == 14_000 + 8 * offset
    assert row["値"]["外周の通り芯間の和_mm"] == 2 * (first_dimension + 4000) + 8 * offset
    assert {key for key, *_ in witnesses} <= set(row["頼った値"])
    if expected == "仮":
        assert question["状態"] == "開いている"
    else:
        assert question is None


def test_08_open_outline_reports_the_missing_edge_on_the_paper():
    job = shape_job()
    job["土台"]["縮尺_mm_per_紙pt"] = 10
    job["紙面に戻す"] = lambda p: tuple(v / 10 for v in p)
    contour = edges(ring(100, 100, 3100, 4100))[:-1]

    row, question, polygon = stage._outline(job, contour, {}, tolerance=geometry.TOLERANCE_MM)
    assert row["状態"] == "仮" and polygon is None
    assert question["入力の型"] == "I2" and question["状態"] == "開いている"
    missing = question.get("閉じない辺_紙pt", [])
    assert len(missing) == 1
    assert {tuple(p) for p in missing[0]} == {(10, 10), (10, 410)}


@pytest.mark.parametrize("code", ["B1", None], ids=["width", "unlabelled_default"])
def test_09_beam_consumes_section_selection(code):
    job = shape_job()
    source = beam_source(符号=code)
    correct = beam_section(code="B1")
    if code is None:
        sections = [correct]
    else:
        sections = [correct, beam_section("other-section", width=270)]
    first, questions = stage._beam(source, [], beam_supports(), job, sections, [], beam_dimension(1000), None, {})
    assert first["状態"] == "仮"
    (question,) = questions

    answer = {"選んだ": "written-section"}
    checked, questions = stage._beam(
        source, [], beam_supports(), job, sections, [], beam_dimension(1000), None, {question["番号"]: answer},
    )
    assert checked["状態"] == "確定"
    assert checked["値"]["幅_mm"] == 200
    assert checked["値"]["長さの照合"] is True
    assert "written-section" in checked["頼った値"]
    assert [q["番号"] for q in questions if q["状態"] == "閉じた"] == [question["番号"]]


def test_09_matching_single_rail_geometry_cannot_vouch_for_a_missing_detail():
    job = shape_job()
    detail_line = [(100, 400), (1100, 400)]
    source = beam_source(線の端_mm=None, 見える線_mm=[(100, 200), (1100, 200)], 原線=0, 片寄り側=1)
    job["線"] = [(0, line(100, 200, 1100, 200))]
    baseline, _ = stage._beam(source, [], beam_supports(), job, [beam_section()], [], beam_dimension(1000), None, {})
    assert baseline["状態"] == "仮"
    assert baseline["値"]["補った線_mm"] == detail_line

    source["値"]["詳細図の照合"] = {"記録": "detail-that-does-not-exist", "補った線_mm": detail_line}
    checked, questions = stage._beam(
        source, [], beam_supports(), job, [beam_section()], [], beam_dimension(1000), None, {},
    )
    assert checked["状態"] == "仮"
    assert "detail-that-does-not-exist" not in checked["頼った値"]
    assert any(q["手"] == "6-2" and q["状態"] == "開いている" for q in questions)


def test_09_one_rail_uses_a_submitted_offset_without_self_confirming():
    job = shape_job()
    source = beam_source(線の端_mm=None, 見える線_mm=[(100, 200), (1100, 200)], 原線=0)
    job["線"] = [(0, line(100, 200, 1100, 200))]
    dimensions = [*beam_dimension(1000), {
        "記録": "offset-text", "端_mm": [(140, 200), (140, 400)], "寸法_mm": 200,
        "原文": "200", "bbox_紙pt": [140, 280, 165, 310],
    }]
    first, questions = stage._beam(
        source, [], beam_supports(), job, [beam_section()], [], dimensions, None, {},
    )
    assert first["値"]["補った線_mm"] is None
    (question,) = questions
    checked, _ = stage._beam(
        source, [], beam_supports(), job, [beam_section()], [], dimensions, None,
        {question["番号"]: {"選んだ": 1, "片寄り側": 1, "片寄りの寸法_mm": 200,
                           "根拠の記録": "offset-text", "根拠_紙pt": [140, 280, 165, 310]}},
    )
    assert checked["値"]["補った線_mm"] == [(100, 400), (1100, 400)]
    assert checked["状態"] == "仮"


def test_10_resolves_both_ends_by_checking_candidate_pairs():
    job = shape_job()
    source = beam_source()
    supports = beam_supports((100, 120), (1100, 1080))
    rails = source["値"]["線の端_mm"]
    members = stage._candidate_members(supports, [], job)
    assert [len(geometry.end_candidates(rails, members, side)) for side in (0, 1)] == [2, 2]

    row, questions = stage._beam(
        source, [], supports, job, [beam_section()], [], beam_dimension(1015), None, {},
    )
    assert row["値"]["両端の接続"] == ["left-0", "right-0"]
    assert row["値"]["長さ_mm"] == 1000
    assert row["値"]["長さの照合"] is True
    assert row["状態"] == "確定"
    assert not [q for q in questions if q["状態"] == "開いている"]


def test_10_human_can_select_both_ends_when_multiple_pairs_agree():
    job = shape_job()
    source = beam_source()
    supports = beam_supports((100, 120), (1100, 1080))
    args = (source, [], supports, job, [beam_section()], [], beam_dimension(1000), None)
    first, questions = stage._beam(*args, {})
    assert first["状態"] == "仮"
    (question,) = questions
    row, questions = stage._beam(*args, {question["番号"]: {"始端": "left-1", "終端": "right-0"}})
    assert row["値"]["両端の接続"] == ["left-1", "right-0"]
    assert row["値"]["長さ_mm"] == 980
    assert row["状態"] == "確定"
    assert sum(q["状態"] == "閉じた" for q in questions) == 1


def test_10_both_ambiguous_ends_can_be_judged_against_the_printed_length():
    asks = []

    def judge(request):
        asks.append((request["型"], request["向き"]))
        return {"端": "1", "根拠": "線が外側の柱面で止まる"}

    row, questions = stage._beam(
        beam_source(), [], beam_supports((100, 120), (1100, 1080)), shape_job(),
        [beam_section()], [], beam_dimension(1000), judge, {},
    )
    assert asks == [("Q9", "始端"), ("Q9", "終端")]
    assert row["値"]["両端の接続"] == ["left-0", "right-0"]
    assert row["値"]["長さ_mm"] == 1000
    assert row["状態"] == "確定"
    assert not [q for q in questions if q["状態"] == "開いている"]


def test_10_fallback_column_faces_supply_the_main_provisional_length():
    source = beam_source(支えの面_mm={
        "始端": [(120, 200), (120, 400)], "終端": [(1080, 200), (1080, 400)],
    })
    row, questions = stage._beam(
        source, [], beam_supports((100, 120), (1100, 1080)), shape_job(),
        [beam_section()], [], beam_dimension(1000), None, {},
    )
    assert row["状態"] == "仮"
    assert row["値"]["柱面で切った仮の長さ_mm"] == 960
    assert sum(q["手"] == "6-3" and q["状態"] == "開いている" for q in questions) == 1
    assert row["値"]["長さ_mm"] == 960
    assert Polygon(row["値"]["外周_mm"]).bounds == (120, 200, 1080, 400)


def opening_owner(job):
    return stage.make_record("floor", "6-5", "床の範囲",
                             {"外周_mm": ring(100, 100, 4100, 4100), "面積_mm2": 16_000_000},
                             "確定", "線", "床の外周", job)


def test_11_text_and_cross_for_one_opening_are_counted_once():
    job = shape_job()
    hole = ring(500, 500, 1300, 1300)
    diagonals = [(hole[0], hole[2]), (hole[1], hole[3])]
    job["線"] = [(i, line(*a, *b)) for i, (a, b) in enumerate(edges(hole) + diagonals)]
    job["原文"] = [mark("開口", 800, 800)]
    cross = {"記号": "×", "意味": "床の開口", "外周_mm": [*hole[2:], *hole[:2]],
             "bbox_紙pt": [500, 500, 1300, 1300], "頼った値": ["raw-cross"]}
    owner = opening_owner(job)

    openings, questions = stage._floor_voids(
        job, [owner], [cross], [], {}, opening_limit_mm2=geometry.OPENING_LIMIT_MM2,
    )
    stage._net_openings([owner], openings, "床", "面積_mm2", "開口控除後の面積_mm2")
    assert len(openings) == 1
    assert openings[0]["値"]["控除する面積_mm2"] == 640_000
    assert {"raw-cross", "raw-plan", "floor"} <= set(openings[0]["頼った値"])
    assert not questions
    assert owner["値"]["開口の控除_mm2"] == 640_000
    assert owner["値"]["開口控除後の面積_mm2"] == 15_360_000


def test_11_reordered_closed_rings_cannot_double_the_deduction():
    job = shape_job()
    hole = ring(500, 500, 1300, 1300)
    witnesses = [
        {"記号": "開口", "外周_mm": hole, "bbox_紙pt": [750, 700, 900, 750], "頼った値": ["raw-text"]},
        {"記号": "×", "意味": "床の開口", "外周_mm": [*hole[2:], *hole[:2]],
         "bbox_紙pt": [500, 500, 1300, 1300], "頼った値": ["raw-cross"]},
    ]
    owner = opening_owner(job)
    rows, questions = stage._floor_voids(job, [owner], witnesses, [], {}, opening_limit_mm2=geometry.OPENING_LIMIT_MM2)
    stage._net_openings([owner], rows, "床", "面積_mm2", "開口控除後の面積_mm2")
    assert owner["値"]["開口の控除_mm2"] == 640_000
    assert owner["値"]["開口控除後の面積_mm2"] == 15_360_000
    assert len(rows) == 1 and not questions
    assert {"raw-text", "raw-cross", "floor"} <= set(rows[0]["頼った値"])


def test_11_human_closed_opening_is_merged_before_deduction():
    job = shape_job()
    hole = ring(500, 500, 1300, 1300)
    job["線"] = [(i, line(*a, *b)) for i, (a, b) in enumerate(edges(hole))]
    candidates = [
        {"記号": "×", "意味": "床の開口", "外周_mm": hole,
         "bbox_紙pt": [500, 500, 1300, 1300], "頼った値": ["raw-cross"]},
        {"記号": "斜線", "bbox_紙pt": [750, 700, 900, 750], "頼った値": ["raw-hatch"]},
    ]
    owner = opening_owner(job)
    args = (job, [owner], candidates, [])
    _, (question,) = stage._floor_voids(*args, {}, opening_limit_mm2=geometry.OPENING_LIMIT_MM2)
    rows, questions = stage._floor_voids(*args, {
        question["番号"]: {"選んだ": "床の開口", "外周_紙pt": [*hole[2:], *hole[:2]]},
    }, opening_limit_mm2=geometry.OPENING_LIMIT_MM2)
    stage._net_openings([owner], rows, "床", "面積_mm2", "開口控除後の面積_mm2")
    assert owner["値"]["開口の控除_mm2"] == 640_000
    assert len(rows) == 1
    assert {"raw-cross", "raw-hatch", "floor"} <= set(rows[0]["頼った値"])
    assert any(q["番号"] == question["番号"] and q["状態"] == "閉じた" for q in questions)


def floor_sections():
    return [
        {"番号": f"section-{code}", "状態": "確定",
         "値": {"符号": code, "部材の種類": "スラブ", "断面": {"厚さ_mm": thickness}}}
        for code, thickness in (("SL1", 160), ("SL2", 220))
    ]


def test_12_selected_slab_mark_remeasures_the_same_floor_with_its_thickness():
    job = shape_job()
    boundary = ring(100, 100, 2100, 2100)
    marks = [{"符号": "SL1", "位置_mm": (500, 400)}, {"符号": "SL2", "位置_mm": (1500, 1500)}]
    args = (job, Polygon(boundary), edges(boundary), marks, [], [], floor_sections(), [])
    first, questions = stage._floor_rows(*args, {})
    (floor,) = first
    (question,) = [q for q in questions if q["手"] == "6-5"]
    assert floor["状態"] == "仮"

    rows, questions = stage._floor_rows(*args, {question["番号"]: {"選んだ": "SL2"}})
    (floor,) = rows
    assert (floor["値"]["符号"], floor["値"]["厚さ_mm"], floor["値"]["面積_mm2"]) == ("SL2", 220, 4_000_000)
    assert floor["状態"] == "確定"
    assert sum(e["小口あり"] for e in floor["辺ごとの接する物"]) == 4
    assert any(q["番号"] == question["番号"] and q["状態"] == "閉じた" for q in questions)


def test_12_selected_raw_edge_closes_floor_and_preserves_small_edges():
    job = shape_job()
    boundary = ring(100, 100, 2100, 2100)
    segments = edges(boundary)
    job["線"] = [(i, line(*a, *b)) for i, (a, b) in enumerate(segments)]
    marks = [{"符号": "SL1", "位置_mm": (500, 400)}]
    args = (job, Polygon(boundary), segments[:-1], marks, [], [], floor_sections(), [])
    prior, questions = stage._floor_rows(*args, {})
    (waiting,) = [r for r in prior if r["対象"] == "床の輪郭待ち"]
    question = next(q for q in questions if q["番号"] == waiting["問いの番号"])

    rows, questions = stage._floor_rows(*args, {
        question["番号"]: {"原線": [3], "辺_紙pt": [list(p) for p in segments[-1]]},
    })
    assert any(q["番号"] == question["番号"] and q["状態"] == "閉じた" for q in questions)
    (floor,) = [r for r in rows if r["対象"] == "床の範囲"]
    assert (floor["値"]["面積_mm2"], floor["値"]["厚さ_mm"]) == (4_000_000, 160)
    assert sum(e["小口あり"] for e in floor["辺ごとの接する物"]) == 4


def floor_plan(inner):
    truth, roles, base, lists, raw = fixture()
    truth["pages"][0]["figures"][0]["bbox_pt"] = [0, 0, 4200, 4200]
    raw[1].size = (4200, 4200)
    raw[1].words[:] = [mark("SL1", 3500, 3500)]
    boundary = edges(ring(100, 100, 4100, 4100))
    raw[1].segments[:] = [line(*a, *b) for a, b in [*boundary, *inner]]
    handoff = base["図の土台"]["渡す図"]["plan"]
    handoff["通り芯_mm"] = {"X": {"X1": 100, "X2": 4100}, "Y": {"Y1": 100, "Y2": 4100}}
    lists["断面"] = floor_sections()
    return truth, roles, base, lists, {}, {}, raw


@pytest.mark.parametrize("width, deduction", [(1000, 0), (1001, 500_500)])
def test_13_floor_opening_threshold_from_raw_lines_to_handoff(width, deduction):
    hole = ring(500, 500, 500 + width, 1000)
    result = stage.run_stage(*floor_plan([*edges(hole), (hole[0], hole[2]), (hole[1], hole[3])]))
    (floor,) = [r for r in result["床"] if r["対象"] == "床の範囲"]
    (opening,) = result["開口"]
    assert opening["状態"] == "確定"
    assert opening["値"]["床"] == floor["番号"]
    assert opening["値"]["開口の内法の面積_mm2"] == width * 500
    assert opening["値"]["控除する面積_mm2"] == deduction
    assert floor["値"]["開口の記録"] == [opening["番号"]]
    assert Polygon(floor["値"]["外周_mm"]).area == floor["値"]["面積_mm2"]
    assert floor["値"]["面積_mm2"] == 16_000_000
    assert floor["値"]["開口の控除_mm2"] == deduction
    assert floor["値"]["開口控除後の面積_mm2"] == 16_000_000 - deduction


def test_13_opening_candidate_cannot_erase_a_slab_mark_within_its_boundary():
    hole = ring(500, 500, 1501, 1000)
    args = floor_plan([*edges(hole), (hole[0], hole[2]), (hole[1], hole[3])])
    args[-1][1].words.append(mark("SL2", 800, 900))

    result = stage.run_stage(*args)
    assert any(r["値"].get("符号") == "SL2" for r in result["床"] if r["対象"] == "床の範囲")
    candidates = result["開口"]
    assert len(candidates) == 1 and candidates[0]["状態"] == "仮"
    assert candidates[0]["値"].get("控除する面積_mm2") is None


@pytest.mark.parametrize("ink", [
    pytest.param([((500, 500), (1000, 1000)), ((500, 1000), (1000, 500))], id="open-cross"),
    pytest.param([((500, 500), (750, 750)), ((600, 500), (850, 750))], id="hatch"),
])
def test_14_suspicious_open_mark_survives_as_a_located_unmeasured_candidate(ink):
    result = stage.run_stage(*floor_plan(ink))
    assert len(result["開口"]) == 1
    (candidate,) = result["開口"]
    assert candidate["状態"] == "仮"
    assert candidate["値"].get("控除する面積_mm2") is None
    assert candidate["根拠の位置"]["紙の上の位置"]["bbox_pt"] == [
        min(p[0] for edge in ink for p in edge), min(p[1] for edge in ink for p in edge),
        max(p[0] for edge in ink for p in edge), max(p[1] for edge in ink for p in edge),
    ]
    assert sum(q["番号"] == candidate["問いの番号"] and q["状態"] == "開いている" for q in result["questions"]) == 1


def test_14_not_a_floor_opening_closes_the_original_question_with_evidence():
    job = shape_job()
    owner = opening_owner(job)
    mark_candidate = {"記号": "斜線の候補", "外周_mm": ring(500, 500, 1300, 1300),
                      "bbox_紙pt": [500, 500, 1300, 1300], "頼った値": ["raw-hatch"]}
    args = (job, [owner], [mark_candidate], [])
    first, (question,) = stage._floor_voids(*args, {}, opening_limit_mm2=geometry.OPENING_LIMIT_MM2)
    assert first[0]["状態"] == "仮"
    answer = {"選んだ": "床の開口ではない"}
    rows, questions = stage._floor_voids(
        *args, {question["番号"]: answer}, opening_limit_mm2=geometry.OPENING_LIMIT_MM2,
    )
    (closed,) = [q for q in questions if q["番号"] == question["番号"]]
    assert closed["状態"] == "閉じた" and closed["答え"] == answer
    (excluded,) = rows
    assert excluded["番号"] == first[0]["番号"]
    assert "raw-hatch" in excluded["頼った値"]
    assert excluded["値"].get("控除する面積_mm2") is None
    stage._net_openings([owner], rows, "床", "面積_mm2", "開口控除後の面積_mm2")
    assert owner["値"]["開口控除後の面積_mm2"] == 16_000_000


def test_contact_inventory_certifies_only_full_faces_for_verification():
    job = shape_job()
    shape = [(0, 0), (30, 0), (30, 20), (0, 20)]
    sides = [(shape[i], shape[(i + 1) % len(shape)]) for i in range(len(shape))]
    contacts = [{"面": face, "辺": edge, "接する物": "地盤"}
                for face in ("側面", "上端", "下端") for edge in sides]
    def member(number, edges, **value):
        return stage.make_record(number, "6-7", "壁の形", {"外周_mm": shape, **value},
                                 "確定", "線", "合成の原線", job, edges=edges)
    complete = member("complete", contacts)
    partial = member("partial", contacts[:-1])
    openings = member("with-opening", contacts, 開口の記録=["opening"])
    unclassified = member("unclassified", [{**contacts[0], "接する物": "不明"}, *contacts[1:]])
    assert stage._contact_inventory([complete, partial, openings, unclassified], {"地盤"}) == [True, False, True, False]
    assert complete["値"]["辺の一覧を確認"] is True
    assert partial["値"]["辺の一覧を確認"] is False
    assert openings["値"]["辺の一覧を確認"] is False
    assert unclassified["値"]["辺の一覧を確認"] is True


def test_dimension_evidence_carries_native_plan_scope():
    job = shape_job()
    job["棟"] = "building"
    job["土台"]["縮尺_mm_per_紙pt"] = 10
    job["紙面に戻す"] = lambda p: [v / 10 for v in p]
    job["線"] = [(1, line(100, 200, 1100, 200))]
    raw = stage.intake.PageRaw(1, (500, 500), words=[mark("1000", 60, 17)])
    _, records = stage._dimension_evidence(job, raw)
    assert len(records) == 1
    assert {key: records[0]["値"][key] for key in ("棟", "図", "床の階")} == {
        "棟": "building", "図": "plan", "床の階": "1階",
    }


def test_confirmed_human_outline_retains_old_edges_as_history_for_checks():
    from src.services.harness_v2.s9_stage import _polygon_input

    job = shape_job()
    job["土台"]["通り芯_mm"] = {"X": {"X1": 100, "X2": 1100}, "Y": {"Y1": 100, "Y2": 1100}}
    outline = ring(100, 100, 1100, 1100)
    contour = edges(outline)[:-1]
    job["寸法の根拠"] = [
        {"記録": "X", "端_mm": [(100, 100), (1100, 100)], "寸法_mm": 1000},
        {"記録": "Y", "端_mm": [(100, 100), (100, 1100)], "寸法_mm": 1000},
    ]
    _, question, _ = stage._outline(job, contour, {}, tolerance=20)
    row, _, _ = stage._outline(job, contour, {
        question["番号"]: {"外周_紙pt": list(outline), "周長_mm": 4000},
    }, tolerance=20)
    assert row["状態"] == "確定"
    assert _polygon_input(row, outline=True)["値"]["輪郭_mm"]
    assert row["値"]["閉じない辺_mm"] == []
    assert row["差し替え"]["前の値"]["閉じない辺_mm"]


def test_approved_beam_end_note_is_used_only_on_the_matched_face():
    from test_harness_v2_c7_stage import beam, run, review_ok

    job = shape_job()
    job["土台"]["縮尺_mm_per_紙pt"] = 1
    rails = [[(100, 200), (1100, 200)], [(100, 400), (1100, 400)]]
    text = "B1の天端を120 mm下げる"
    note = {"状態": "確定", "言い回し": text, "根拠の記録": "note", "採用した面": {
        "面の番号": "end", "図": "plan", "部材の符号": "B1", "面の線_紙pt": [(100, 200), (100, 400)]},
        "意味": [{"種類": "高さの既定", "中身": {"対象": "B1", "値": "120", "単位": "mm"},
                  "原文": text}],
    }
    updates = stage._beam_end_notes([note], job, {"符号": "B1"}, rails)
    assert set(updates) == {"始端"}
    source = beam(**{"梁端の天端の補正": updates})
    result = run(beams=[source], reviewer=review_ok)
    record, = result["梁の高さ"]
    value = record["値"]
    assert value["梁端の天端の床からの高さ_mm"] == {"始端": value["天端の床からの高さ_mm"] - 120}
    assert "note" in record["頼った値"]
    note["採用した面"]["図"] = "other"
    assert not stage._beam_end_notes([note], job, {"符号": "B1"}, rails)


@pytest.mark.parametrize("duplicate", [False, True])
def test_opening_review_keeps_receipt_and_human_choice_when_excluded_or_merged(duplicate):
    from PIL import Image
    from src.services.harness_v2 import pipeline
    from src.services.harness_v2.pipeline_ai import PipelineAI

    job = shape_job()
    owner = opening_owner(job)
    hole = ring(500, 500, 1300, 1300)
    candidates = []
    if duplicate:
        candidates.append({"記号": "開口", "外周_mm": hole, "頼った値": ["raw-cross"]})
    candidates.append({"記号": "斜線", "原文": "斜線は開口を示す", "外周_mm": hole,
                       "bbox_紙pt": [100, 100, 180, 130], "頼った値": ["raw-hatch"]})
    number = f"plan-S6-floor-void-{len(candidates)}"
    human = "Q-" + number
    answer = {"選んだ": "床の開口" if duplicate else "床の開口ではない",
              "答えた人": "検証者"}
    with PipelineAI(pipeline.MockAnswers("normal"), lambda _: Image.new("RGB", (300, 300)),
                    {1: (300, 300)}) as ai:
        rows, questions = stage._floor_voids(job, [owner], candidates, [], {human: answer},
                                             opening_limit_mm2=geometry.OPENING_LIMIT_MM2,
                                             judge=ai.for_stage("S6"))
        receipt = ai.receipts["Q13-" + number]
        pipeline._link_stage_receipts(ai.receipts, rows, questions)
        record, = rows
        assert [item["番号"] for item in receipt["採用した段の記録"]] == [record["番号"]]
        proof = record["値"]["同じ開口の根拠"][0] if duplicate else record
        assert proof["問いの番号"] == human
        assert proof["人の答え"] == answer
        assert proof["AI の試行"][0]["番号"] == "Q13-" + number
        assert bool(record["値"].get("対象外")) == (not duplicate)


def test_provisional_clear_span_from_category_review_reaches_a_provisional_length():
    source = beam_source(支えの面_mm={
        "始端": [(120, 200), (120, 400)], "終端": [(1080, 200), (1080, 400)],
    }, 内法の長さは仮="区分の配置が確認待ち", 内法の長さ_mm=960)
    source["状態"], source["問いの番号"] = "仮", "Q-upstream"
    row, _ = stage._beam(
        source, [], beam_supports((100, 120), (1100, 1080)), shape_job(),
        [beam_section()], [], beam_dimension(1000), None, {},
    )
    assert row["状態"] == "仮" and row["値"]["長さ_mm"] == 960
    assert row["値"]["長さの照合"] is None
    assert row["理由"] == "両端の支持面から仮の長さを出した。上流の区分の配置が確認待ち"


def _span_source(**updates):
    """線の対から起きた梁。符号はあるが種類を持たない。"""
    source = beam_source(線の照合済み=True, **updates)
    source["状態"] = "仮"
    source["値"].pop("種類", None)
    return source


def test_span_beam_passes_kind_when_one_section_is_decided_even_if_listed_twice():
    section = beam_section(code="B1")
    section["値"]["部材の種類"] = "大梁"
    source = _span_source()
    source["頼った値"].append(section["番号"])
    # 同じ記録が断面の一覧と人が確かめた記録の両方から来ても、一つに決まる。
    row, _ = stage._beam(source, [], beam_supports(), shape_job(), [section, section], [], beam_dimension(1000), None, {})
    assert row["値"]["種類"] == "大梁"
    assert row["値"]["断面の記録"] == section["番号"]
    assert row["値"]["断面"]["せい_mm"] == 400


def test_span_beam_without_one_decided_section_stays_without_kind():
    first, second = beam_section("section-a", "B1"), beam_section("section-b", "B1")
    second["値"]["断面"]["せい_mm"] = 500  # 同じ符号・同じ幅でせいが違う二つの記録
    source = _span_source()
    row, _ = stage._beam(source, [], beam_supports(), shape_job(), [first, second], [], beam_dimension(1000), None, {})
    assert not row["値"].get("種類") and not row["値"].get("断面の記録")
    row, _ = stage._beam(source, [], beam_supports(), shape_job(), [], [], beam_dimension(1000), None, {})
    assert not row["値"].get("種類") and not row["値"].get("断面の記録")


def _observed_source(**updates):
    faces = {"始端": [(100, 200), (100, 400)], "終端": [(1100, 200), (1100, 400)]}
    ends = {"始端": "left-0", "終端": "right-0"}
    value = {"線の照合済み": True, "区分の配置待ち": "order", "両端の支え": ends, "支えの面_mm": faces,
             "内法の長さ_mm": 1000, "内法の長さは仮": "区分の配置が確認待ち",
             "支えの面の観測": {"両端の支え": ends, "支えの面_mm": faces, "内法の長さ_mm": 1000}}
    return {**beam_source(**{**value, **updates}), "状態": "仮"}


def test_provisional_beam_can_verify_direct_contacts_but_not_approve_the_placement():
    row, _ = stage._beam(_observed_source(), [], beam_supports(), shape_job(),
                         [beam_section()], [], beam_dimension(1000), None, {})
    assert row["状態"] == "仮" and row["値"]["長さの照合"]
    assert row["値"]["両端の接続"] == ["left-0", "right-0"]
    assert {"left-0", "right-0"}.issubset(row["頼った値"])
    assert row["値"]["接続の根拠"] and row["値"]["柱面で切った仮の長さ_mm"] == 1000


def test_provisional_beam_does_not_adopt_a_projected_ambiguous_or_inconsistent_connection():
    for source, members, dimensions in (
        (_observed_source(端の面の拾い方={"採った扱い": "台まで延長"}), beam_supports(), []),
        (_observed_source(), beam_supports((100, 100)), []),
        (_observed_source(端ごとの確認待ち={"始端": "支えの種類を確認"}), beam_supports(), []),
        (_observed_source(支えの面の観測={"内法の長さ_mm": 1000}), beam_supports(), []),
        (_observed_source(内法の長さ_mm=1500), beam_supports(), []),
        (_observed_source(), beam_supports(), beam_dimension(1400)),
        (_observed_source(), beam_supports(), beam_dimension(1400) + beam_dimension(1000)),
    ):
        row, _ = stage._beam(source, [], members, shape_job(), [beam_section()], [], dimensions, None, {})
        assert row["状態"] == "仮" and row["値"]["両端の接続"] == [None, None]
        assert "接続の根拠" not in row["値"]
