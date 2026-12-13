"""部材形状の各手と出口を、独立した合成図の数値で確かめる。"""

import math

import pytest
from shapely.geometry import Polygon

from test_harness_v2_s4 import fixture, line, mark
from src.services.harness_v2 import gates, s0_intake, s4_stage, s5_stage
from src.services.harness_v2 import s6_geometry as geometry
from src.services.harness_v2 import s6_stage as stage
from src.services.harness_v2 import s6_details as details


def ring(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def edges(points):
    return list(zip(points, [*points[1:], points[0]]))


def test_6_0_external_outline_checks_independent_grid_perimeter_and_retains_gaps():
    lines = edges(ring(0, 0, 3000, 4000))
    polygon, missing = geometry.outline(lines)
    assert polygon.area == 12_000_000 and not missing
    assert geometry.grid_perimeter(polygon, {"X": {"A": 0, "B": 3000}, "Y": {"C": 0, "D": 4000}}) == 14_000
    assert geometry.outline(lines[:-1])[0] is None
    assert len(geometry.outline(lines[:-1])[1]) == 3


def test_6_1_uses_list_width_and_independently_checks_length_within_20mm():
    lines = [[(0, 0), (1000, 0)], [(0, 300), (1000, 300)]]
    result = geometry.beam_measure(lines, 330, 1020)
    assert result["幅_mm"] == 330 and result["線の幅_mm"] == 300
    assert not result["幅の照合"]
    assert result["長さの照合"] is True
    assert geometry.beam_measure(lines, 300, 1020.01)["長さの照合"] is False
    assert geometry.beam_measure(lines, 300, None)["長さの照合"] is None


def test_6_2_one_rail_moves_across_the_grid_but_needs_independent_detail():
    rail = [(10, 100), (500, 100)]
    assert geometry.second_rail(rail, 300, grid_point=(10, 0)) == [(10, -200), (500, -200)]
    assert geometry.second_rail(rail, 300, offset_side=1) == [(10, 400), (500, 400)]
    assert geometry.second_rail(rail, 300) is None
    assert geometry.second_rail(rail, 300, grid_point=(10, 100)) is None


def test_6_3_a_wide_beam_ends_at_an_orthogonal_beam_not_a_narrow_column():
    rails = [[(100, 0), (1000, 0)], [(100, 350), (1000, 350)]]
    column = {"番号": "column", "外周_mm": ring(0, 45, 100, 300), "種類": "柱"}
    crossing = {"番号": "cross", "外周_mm": ring(0, -200, 110, 500), "種類": "梁", "向き_deg": 90}
    candidates = geometry.end_candidates(rails, [column, crossing], 0)
    assert [r["番号"] for r in candidates] == ["cross"]
    assert candidates[0]["面_mm"] == [(110, 0), (110, 350)]


def test_6_4_unlabelled_pair_needs_a_unique_scoped_default():
    entry = {"番号": "default", "状態": "確定", "値": {"既定": True, "部材の種類": "梁",
             "範囲": {"階": "2階"}, "断面": {"幅_mm": 200}}}
    assert stage.default_sections([entry], {"床の階": "1階", "図": "p"}, "梁", 200) == []
    assert stage.default_sections([entry], {"床の階": "2階", "図": "p"}, "梁", 200) == [entry]


def test_6_5_cantilever_boundary_is_a_small_end_and_each_beam_edge_is_named():
    slab_outline = edges(ring(0, 0, 1000, 1000))
    beam = Polygon(ring(-100, 0, 100, 1000))
    regions, _ = geometry.floor_regions([beam], slab_outline)
    (floor,) = [r for r in regions if r.bounds == (100, 0, 1000, 1000)]
    assert floor.area == 900_000
    boundaries = geometry.contacts(floor, [("beam", beam)], exposed=True)
    assert {e["接する物"] for e in boundaries} == {"beam", "小口"}
    assert len(boundaries) == 4 and sum(e["接する物"] == "小口" for e in boundaries) == 3


@pytest.mark.parametrize("size,deducts", [(1000, False), (1001, True)])
def test_6_6_floor_opening_at_threshold_and_jambs_are_recorded(size, deducts):
    hole = Polygon(ring(0, 0, size, 500))
    out = geometry.opening(size * 500, geometry.ring_edges(hole), "floor")
    assert out["抜く"] is deducts
    assert all(e["面"] == "開口の見込み" for e in out["辺ごとの接する物"])
    assert out["控除する面積_mm2"] == (size * 500 if deducts else 0)


def test_6_7_wall_length_end_and_height_with_connection_area_threshold():
    wall = Polygon(ring(0, 0, 1500, 400))
    right = Polygon(ring(1500, -100, 1800, 500))
    out = geometry.wall_faces(wall, 1500, 2500, [("column", right)], 0, "upper-beam", True)
    assert out["両面の外形の面積_mm2"] == 7_500_000
    assert out["柱・梁側の控除候補"][0]["接続面積_mm2"] == 1_000_000
    assert out["柱・梁側の控除候補"][0]["引く"] is False
    assert any(e["接する物"] == "小口" for e in out["辺ごとの接する物"])
    assert geometry.wall_faces(wall, 1500, 2501, [("column", right)], 0)["柱・梁側の控除候補"][0]["引く"]


def test_6_8a_compares_counts_by_symbol_and_does_not_confuse_a_missing_table_with_zero():
    match = details.joinery_counts([{"記号": "A1", "個数": 2}], [{"記号": "A1"}, {"記号": "A1"}, {"記号": "B1"}])
    assert match == {"A1": (2, 2), "B1": (1, None)}


def test_6_8b_q14_rechecks_the_verbatim_dimensions_before_saving_the_kind():
    seen = []
    table = {"記号": "XX1", "幅の原文": "1,200", "高さの原文": "800", "個数": 1,
             "切り出し": {"頁": 2, "bbox_紙pt": [0, 0, 10, 10]}}
    wall = {"頁": 1, "bbox_紙pt": [0, 0, 10, 10]}

    def judge(request):
        seen.append(request)
        return {"種類": "窓", "床まで届く": False, "幅": "1200" if len(seen) == 1 else "1,200",
                "高さ": "800", "記号の頭の字": "XX", "根拠": "姿図", "読み方の候補": []}

    accepted, attempts = details.ask_joinery("joinery", table, wall, (1, 1), judge)
    assert accepted["種類"] == "窓"
    assert [row["型"] for row in attempts] == ["Q14", "Q11"]
    assert details.ask_joinery("joinery", table, wall, (3, 1), judge)[0] is None


def test_6_8_counts_each_wall_face_and_keeps_unknown_opening_pending():
    assert details.wall_opening({"幅_mm": 1000, "高さ_mm": 600}, vertical_ring=ring(0, 0, 1000, 600))[
        "控除する面積_mm2"] == 1_200_000
    assert details.wall_opening({"幅_mm": None, "高さ_mm": 600}, vertical_ring=None) is None


def test_6_9_stair_four_surfaces_and_independent_rise_check():
    out = details.stair_faces(10, 280, 180, 1000, 1800, 2800, {"左": "wall", "右": "小口"})
    assert out["寸法の照合"] is True
    assert out["面積_mm2"]["底面"] == pytest.approx(math.hypot(2800, 1800) * 1000)
    assert out["面積_mm2"]["踏面"] == 2_800_000
    assert out["面積_mm2"]["蹴上"] == 1_800_000
    assert out["面積_mm2"]["ささら"] == pytest.approx(252_000)
    assert not details.stair_faces(10, 280, 180, 1000, 1821, 2800, {})["寸法の照合"]


def test_6_9a_small_part_requires_a_source_section_or_four_proof_fields():
    output = details.small_part([{"面": "側面", "長さ_mm": 300, "型枠あり": True}], 1000, "detail")
    assert output["面積_mm2"] == {"側面": 300_000}
    assert details.small_part([], 1000, None) is None
    proof = stage.manual_proof("6-9a", {"図番": "F01", "切り出し画像": "test", "通り": ["A1"]},
                               ("断面なし", "別図なし", "人に確認"), {"番号": "q", "答え": None})
    assert set(proof) == set(s0_intake.HAND_PICK_PROOF)


def test_6_9b_ground_defaults_and_neighbour_boundary_question():
    assert details.ground_face("基礎", "底面", "地盤") == (False, "基準の既定")
    assert details.ground_face("基礎梁", "側面", "地盤") == (True, "基準の既定")
    assert details.ground_face("基礎梁", "側面", "地盤", note="地山打ち") == (False, "注記")
    assert details.ground_face("基礎梁", "側面", "地盤", adjacent=None) == (None, "隣地の確認待ち")


def test_6_10_retains_support_identity_and_real_geometry_with_a_separate_paper_position():
    job = {"頁": "PLAN", "床の階": "1階", "図": "p"}
    row = stage.make_record("a", "6-10", "柱の形", {"外周_mm": ring(10, 20, 30, 50)}, "仮",
                            "線", "高さは次の段", job, paper=[1, 2, 3, 5],
                            refs=["section"], edges=[{"辺": [[10, 20], [30, 20]], "接する物": "b"}])
    assert set(s0_intake.RECORD_KEYS) <= row.keys()
    assert row["根拠の位置"]["bbox_mm"] == [10, 20, 30, 50]
    assert row["根拠の位置"]["紙の上の位置"]["bbox_pt"] == [1, 2, 3, 5]
    assert row["値"]["階識別子"] == "1FL"
    assert row["頼った値"] == ["section"]


def test_6_gate_has_three_separate_ratios_and_keeps_an_upstream_failure_distinct():
    sources = {stage.LENGTH: [True, False], stage.CONTACT: [True, True], stage.JOINERY: [False]}
    gate = stage.exit_gate(sources, [], [], {}, pending={})
    assert [gate[key] for key in stage.METRICS] == [[1, 2], [2, 2], [0, 1]]
    assert gate["門"] == gates.PROVISIONAL
    assert stage.exit_gate(sources, [], [], {"座標": 1}, pending={})["門"] == gates.STOP


def test_6_gate_records_i6_when_reviewer_cannot_answer():
    truth, roles, base, lists, raw = fixture(ready=False)
    symbols = s4_stage.run_stage(truth, roles, base, lists, raw)
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    result = stage.run_stage(
        truth, roles, base, lists, symbols, supports, raw,
        reviewer=lambda _: {"失敗": "審査の資料が足りない"},
    )
    [question] = [q for q in result["questions"] if q["種類"] == "審査"]
    assert question["入力の型"] == "I6" and question["状態"] == "開いている"
    review = next(row for row in result["records"] if row["番号"] == "S6-review")
    assert review["問いの番号"] == question["番号"]
    assert review["状態"] == "不明"
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_s6_handoff_keeps_a_beam_observed_on_an_unscaled_original():
    truth, roles, base, lists, raw = fixture(ready=False)
    symbols = s4_stage.run_stage(truth, roles, base, lists, raw)
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    result = stage.run_stage(truth, roles, base, lists, symbols, supports, raw)
    assert result["gate"][stage.LENGTH] == [0, 1]
    assert result["梁"][0]["状態"] == "仮"
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["records"][-1]["番号"] == "S6-gate"


def test_6_3_q9_options_are_verified_against_the_original_dimension():
    from types import SimpleNamespace

    requests = []
    job = {"頁番号": 1, "紙面に戻す": lambda point: point, "raw": SimpleNamespace(size=(1500, 500), words=[])}
    candidates = [
        {"番号": "a", "面_mm": [(0, 0), (0, 100)]},
        {"番号": "b", "面_mm": [(50, 0), (50, 100)]},
    ]
    other = {"番号": "c", "面_mm": [(1000, 0), (1000, 100)]}

    def judge(request):
        requests.append(request)
        return {"端": "2" if len(requests) == 1 else "1", "根拠": "線が面で止まる"}

    selected, trace = stage._ask_end("beam", job, {"符号": "B1"},
                                     [[(0, 0), (1000, 0)], [(0, 100), (1000, 100)]],
                                     candidates, 0, other, 100, 1000, judge, [0, 0, 1000, 100])
    assert selected == candidates[0]
    assert [item["型"] for item in trace] == ["Q9", "Q11"]
    assert [e["番号"] for e in requests[0]["端の候補"]] == ["1", "2"]


def test_d72_support_and_section_handoff_keeps_building_mm_and_exact_neighbour():
    truth, roles, base, lists, raw = fixture()
    support = s5_stage.record("support", "交点の支え", {
        "種類": "柱", "図": "plan", "床の階": "1階", "階識別子": "基礎",
        "外周_mm": ring(10, 10, 20, 20), "断面の記録": ["section"]
    }, "確定", "線", "輪郭と断面を確かめた", {"頁": "PLAN"}, refs=["section"], box=[5, 5, 10, 10])
    result = stage.run_stage(truth, roles, base, lists, {}, {"支え": [support]},
                             raw, evidence={"辺の確認": {"support": "周囲に他の部材なし"}})
    (row,) = result["支え"]
    assert row["値"]["元の部材"] == "support"
    assert row["値"]["階識別子"] == "基礎"
    assert row["値"]["断面の記録"] == ["section"]
    assert row["根拠の位置"]["bbox_mm"] == [10, 10, 20, 20]
    assert row["根拠の位置"]["紙の上の位置"]["bbox_pt"] == [5, 5, 10, 10]
    assert len(row["辺ごとの接する物"]) == 4
    assert not stage._contact_pass(row, {"小口"})
    assert result["gate"][stage.CONTACT] == [0, 1]


def test_floor_void_cross_uses_four_actual_corners_without_creating_two_floors():
    border = Polygon(ring(0, 0, 4000, 4000))
    hole = Polygon(ring(1000, 1000, 1800, 1800))
    ink = [*edges(ring(1000, 1000, 1800, 1800)), ((1000, 1000), (1800, 1800)), ((1000, 1800), (1800, 1000))]
    result = geometry.crossed_regions([border], ink)
    assert len(result) == 1 and result[0].equals(hole)


def test_wall_uses_the_upper_beam_before_a_slab_and_keeps_both_floor_references():
    wall = {"番号": "w", "値": {"階識別子": "1FL", "線の端_mm": [[(0, 0), (3000, 0)], [(0, 200), (3000, 200)]]}}
    beam = {"番号": "b", "状態": "確定", "値": {"階識別子": "2FL", "外周_mm": ring(0, -30, 3000, 230),
            "断面": {"せい_mm": 550}, "天端の床からの高さ_mm": -50}}
    slab = {"番号": "s", "状態": "確定", "値": {"階識別子": "2FL", "外周_mm": ring(0, -30, 3000, 230), "厚さ_mm": 180}}
    house = {"階": {"1FL": {"状態": "確定", "高さ_1階基準_mm": 0},
                   "2FL": {"状態": "確定", "高さ_1階基準_mm": 3800}}}
    result = stage._height_for_wall(wall, [beam], [slab], {"高さ": {"全体": house}})
    assert result["下端_mm"] == 0
    assert result["上端_mm"] == 3200
    assert result["上に接する部材"] == "b"
    assert result["上の接続面積_mm2"] == 600_000
    assert "S2-height-all-2FL" in result["頼った値"]


def test_known_two_line_beam_measures_the_actual_faces_through_the_stage():
    from test_harness_v2_s5 import foundation_plan

    truth, roles, base, lists, symbols, raw = foundation_plan()
    lists["断面"].append({
        "番号": "beam-section", "状態": "確定", "値": {
            "符号": "FG1", "部材の種類": "大梁", "断面": {"幅_mm": 100, "せい_mm": 150},
        },
        "根拠の位置": {"頁": "LIST", "bbox_mm": None, "紙の上の位置": {"bbox_pt": [5, 6, 8, 9]}},
    })
    symbols["スパン"][0]["値"].update({"階識別子": "基礎", "寸法の文字_mm": 600, "寸法の記録": "dim"})
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    result = stage.run_stage(truth, roles, base, lists, symbols, supports, raw)
    (beam,) = result["梁"]
    assert beam["状態"] == "確定"
    assert beam["値"]["長さ_mm"] == 600
    assert beam["値"]["上の階の柱へ渡す断面"]["断面の記録"] == "beam-section"
    assert beam["値"]["断面の根拠の位置"]["bbox_mm"] is None
    assert result["gate"][stage.LENGTH] == [1, 1]


def test_d40_unknown_boundaries_keep_the_exterior_foundation_faces_as_questions():
    from test_harness_v2_s5 import foundation_plan

    truth, roles, base, lists, symbols, raw = foundation_plan()
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    result = stage.run_stage(truth, roles, base, lists, symbols, supports, raw)
    ground = [r for r in result["records"] if r["手"] == "6-9b"]
    assert ground
    assert all(r["状態"] == "仮" and r["問いの番号"] for r in ground)


def test_shape_judge_sends_q9_overlays_and_q14_both_crops_as_png():
    from PIL import Image
    from src.services.harness_v2 import ai_roles

    class Fake:
        def __init__(self):
            self.images = []

        async def analyze_with_prompt(self, png, system, user, *, response_schema, **kwargs):
            self.images.append(png)
            if "端" in response_schema["required"]:
                return {"success": True, "端": "1", "根拠": "線"}
            return {"success": True, "種類": "窓", "床まで届く": False, "幅": "90", "高さ": "80",
                    "記号の頭の字": "XY", "根拠": "姿図", "読み方の候補": []}

    fake, ledger = Fake(), ai_roles.AiLedger()
    judge = ai_roles.make_shape_judge(fake, ledger, lambda p: Image.new("RGB", (80, 40), "white"),
                                      {1: (80, 40), 2: (80, 40)})
    request = {"型": "Q9", "番号": "end", "問い": "梁端", "頁番号": 1, "切り出し_紙pt": [0, 0, 40, 40],
               "端の候補": [{"番号": "1", "線_紙pt": [(15, 10), (15, 30)]}]}
    assert judge(request)["端"] == "1"
    assert judge({"型": "Q14", "番号": "door", "問い": "建具", "見せる図": {"頁": 1, "bbox_紙pt": [0, 0, 40, 40]},
                  "壁の切り出し": {"頁": 2, "bbox_紙pt": [0, 0, 40, 40]}})["種類"] == "窓"
    assert len(fake.images) == 2 and all(image.startswith(b"\x89PNG") for image in fake.images)


def test_stair_detail_text_keeps_only_explicit_dimension_labels():
    dimensions = details.stair_dimensions("階段 ST1 13段 踏面 280 蹴上170 階段幅1200")
    assert dimensions == {"段数": 13, "踏面_mm": 280, "蹴上_mm": 170, "幅_mm": 1200}
    assert details.stair_dimensions("ST1 280 170 1200") == {}


def test_image_only_joinery_table_can_be_entered_by_a_person():
    info = {"頁": "JT", "頁番号": 2, "bbox_紙pt": [0, 0, 50, 40]}
    submitted = {"Q-S6-joinery-unread-1": {"升目": [{"記号": "AW1", "名称": "窓", "幅": "1,000",
                                                               "高さ": "900", "個数": "2"}]}}
    rows, questions, missing = stage._enter_joinery_tables([info], submitted)
    assert not missing
    assert questions[0]["状態"] == "閉じた"
    assert rows[0]["幅_mm"] == 1000 and rows[0]["幅の原文"] == "1,000"
    assert rows[0]["出どころ"] == "人"


def test_unidentified_contours_stay_in_observations_without_becoming_columns():
    truth, roles, base, lists, raw = fixture()
    rows = []
    for i, extra in enumerate([{}, {"符号の札": ["C1"]}, {"断面の候補": [{"記録": "section"}]},
                               {"梁端の近く": True}, {}, {"外周_mm": ring(10, 10, 20, 20)}]):
        rows.append(s5_stage.record(str(i), "支えの輪郭の観測", {
            "図": "plan", "床の階": "1階", "種類": None, "輪郭候補_mm": [[1, 2], [3, 4]],
            **extra,
        }, "不明", "線", "輪郭が閉じない", {"頁": "PLAN"}, box=[5, 5, 10, 10],
            question="Q1" if i == 4 else None))
    result = stage.run_stage(truth, roles, base, lists, {}, {"支え": rows}, raw)
    assert [r["値"]["元の部材"] for r in result["支え"]] == ["1", "2", "3", "4", "5"]
    assert result["gate"]["部材に結び付かない輪郭"] == {"件数": 1, "面積_mm2": None, "元の記録": ["0"]}
    assert len(rows) == 6 and rows[0]["状態"] == "不明"
    upstream = {"支え": rows}
    assert stage.member_supports(upstream, result)["支え"] == rows[1:]
    assert stage.member_supports(upstream, {}) is upstream
    assert stage.contour_inventory_current(upstream, result)
    assert not stage.contour_inventory_current(upstream, {})
    assert stage.contour_inventory_current({"支え": rows[1:]}, {})
    rows[0]["値"]["符号"] = "C2"
    assert stage.member_supports(upstream, result)["支え"] == rows


def test_contour_observation_cannot_reappear_in_end_checks_or_reports_unless_corrected():
    from collections import Counter
    from src.services.harness_v2 import s9_stage, s11_stage

    row = s5_stage.record("obs", "支えの輪郭の観測", {
        "種類": None, "輪郭候補_mm": [[1, 2], [3, 4]],
    }, "不明", "線", "輪郭が閉じない", {"頁": "PLAN"}, box=[5, 5, 10, 10])
    supports = {"支え": [row]}
    shapes = {"gate": {"部材に結び付かない輪郭": {"元の記録": ["obs"]}}}
    _, sources = s9_stage._open_ends(supports, shapes, {}, {}, [], Counter(), {"obs": row})
    assert sources == []
    active, _ = s11_stage._member_sources(supports, shapes, {}, {}, {"obs": row}, Counter())
    assert not active
    moved = {"obs": {**row, "差し替え先": "new"}, "new": {**row, "番号": "new"}}
    active, _ = s11_stage._member_sources(supports, shapes, {}, {}, moved, Counter())
    assert not active
    corrected = {**row, "値": {**row["値"], "種類": "柱", "符号": "C1"}}
    active, _ = s11_stage._member_sources(supports, shapes, {}, {}, {"obs": corrected}, Counter())
    assert active["obs"]["値"]["符号"] == "C1"


@pytest.mark.parametrize("stage_name", ["S7", "S9", "S11"])
def test_stale_contours_require_rebuilding_shapes_before_downstream_reuse(tmp_path, stage_name):
    from hashlib import sha256
    from src.services.harness_v2 import pipeline

    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(b"test")
    for i in range(7):
        data = {"原本の指紋": sha256(pdf.read_bytes()).hexdigest(), "gate": {"門": gates.PROVISIONAL},
                "records": [], "questions": []}
        if i == 5:
            data["支え"] = [{"番号": "obs", "状態": "不明", "対象": "支えの輪郭の観測",
                           "値": {"輪郭候補_mm": [[0, 0], [1, 1]], "種類": None}}]
        pipeline.save_json(tmp_path / f"S{i}.json", data)
    with pytest.raises(ValueError, match="S6 から順に"):
        pipeline.run_stage(stage_name, pdf, None, tmp_path)
