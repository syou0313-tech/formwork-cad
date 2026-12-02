import pytest

from src.services.harness_v2.s0_intake import make_record
from src.services.harness_v2.s9_checks import compare_areas, compare_dimensions, compare_open_ends


def row(number, value, state="確定", **extra):
    result = make_record(number, number, value, state, "線", [], "合成した記録",
                         page="試験図", bbox_mm=[0, 0, 1000, 1000])
    return {**result, **extra}


def ring(x0, x1, y0=0, y1=1000):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def shape(number, points, state="確定", **extra):
    return row(number, {"輪郭_mm": points, **extra}, state)


@pytest.mark.parametrize("length,state", [(980, "確定"), (979, "仮"), (1000, "確定")])
def test_dimension_sums_are_checked_separately_at_the_boundary(length, state):
    span = row("span", {"値": 1000, "単位": "mm"})
    sizes = [row("size-1", {"寸法_mm": 400}), row("size-2", {"寸法_mm": 600})]
    members = [row("beam", {"内法の長さ_mm": length})]
    dimensions, member_lengths = compare_dimensions("X1-X2", [span], sizes, members)
    assert dimensions["値"]["差_mm"] == 0
    assert dimensions["状態"] == "確定"
    assert member_lengths["値"]["差_mm"] == length - 1000
    assert member_lengths["状態"] == state
    assert member_lengths["値"]["戻す手"] == (None if state == "確定" else "9-3")
    assert member_lengths["頼った値"] == ["span", "beam"]


def test_unknown_or_paper_dimensions_are_never_used_as_real_lengths():
    spans = [row("ready", {"値": 500, "単位": "mm"}),
             row("waiting", {"値": 500, "単位": "mm（寸法の数字）"}, "仮")]
    dims = [row("dimension", {"寸法_mm": 1000})]
    dim, member = compare_dimensions("chain", spans, dims, [row("paper", {"内法の長さ_紙mm": 5})])
    assert dim["値"]["通り芯間_mm"] is None
    assert dim["値"]["読んだ長さの和_mm"] == 1000
    assert member["値"]["読んだ長さの和_mm"] is None
    assert member["状態"] == "不明"
    assert member["値"]["戻す手"] == "9-3"


def test_missing_length_chain_is_not_zero_and_custom_tolerance_is_used():
    dims, members = compare_dimensions("chain", [row("span", {"値": 1000, "単位": "mm"})],
                                       [], [row("beam", {"内法の長さ_mm": 995})], tolerance_mm=4)
    assert dims["値"]["読んだ長さの和_mm"] is None
    assert members["状態"] == "仮"
    assert members["値"]["許す差_mm"] == 4


def test_area_detects_overlap_and_gap_even_when_they_cancel():
    outline = shape("outline", ring(0, 1000))
    left = shape("left", ring(0, 500))
    right = shape("right", ring(490, 990))
    result = compare_areas("F1", [left, right], outline)
    by_kind = {r["値"]["検査"]: r for r in result["records"]}
    assert by_kind["面積の和"]["値"]["差_mm2"] == 0
    assert by_kind["面積の和"]["状態"] == "確定"
    assert by_kind["重なり"]["値"]["差_mm2"] == pytest.approx(10_000)
    assert by_kind["すき間"]["値"]["差_mm2"] == pytest.approx(10_000)
    assert by_kind["重なり"]["頼った値"] == ["outline", "left", "right"]
    assert by_kind["すき間"]["頼った値"] == ["outline", "right"]
    assert len(result["records"]) == 3
    assert by_kind["すき間"]["値"]["戻す手"] == "9-3"


def test_closed_adjacent_regions_and_perimeter_holes():
    closed = compare_areas("F1", [shape("l", ring(0, 500)), shape("r", ring(500, 1000))],
                           shape("outline", ring(0, 1000)))
    assert [(r["値"]["検査"], r["状態"]) for r in closed["records"]] == [("面積の和", "確定")]
    hole = ring(400, 600, 400, 600)
    cut = compare_areas("F1", [shape("one", ring(0, 1000), 穴_mm=[hole])],
                        shape("outline", ring(0, 1000), 穴_mm=[hole]))
    assert len(cut["records"]) == 1
    assert cut["records"][0]["値"]["外形の面積_mm2"] == pytest.approx(960_000)


@pytest.mark.parametrize("points", [ring(0, 500)[:-1], [[0, 0], [500, 1000], [500, 0], [0, 1000], [0, 0]]])
def test_open_and_crossed_rings_remain_in_the_result(points):
    result = compare_areas("F1", [shape("bad", points), shape("right", ring(500, 1000))],
                           shape("outline", ring(0, 1000)))
    by_kind = {r["値"]["検査"]: r for r in result["records"]}
    assert by_kind["閉じ"]["値"]["戻す手"] == "9-3"
    assert "bad" in by_kind["閉じ"]["頼った値"]
    assert by_kind["面積の和"]["値"]["差_mm2"] is None
    assert by_kind["面積の和"]["値"]["読めた区画の面積の和_mm2"] == pytest.approx(500_000)


def test_outline_fallback_is_provisional_and_does_not_invent_geometry():
    outline = shape("open", ring(0, 1000)[:-1])
    fallback = row("outer-dim", {"外周の寸法_mm": [1000, 1000]})
    result = compare_areas("F1", [shape("region", ring(0, 1000))], outline, outer_dimensions=fallback)
    total = next(r for r in result["records"] if r["値"]["検査"] == "面積の和")
    assert total["値"]["外形の面積_mm2"] == 1_000_000
    assert total["値"]["外形を確かめた"] is False
    assert total["値"]["差_mm2"] == 0
    assert total["状態"] == "仮"
    assert "outer-dim" in total["頼った値"]
    missing = compare_areas("F1", [], outline)
    assert missing["questions"][0]["入力の型"] == "I2"
    assert missing["records"][0]["問いの番号"] == missing["questions"][0]["番号"]


def test_area_thresholds_order_defects_and_persistent_ones_ask_with_the_difference():
    outline = shape("outline", ring(0, 10000, 0, 10000))
    regions = [shape("left", ring(0, 3000, 0, 10000)), shape("right", ring(3200, 9500, 0, 10000))]
    first = compare_areas("F1", regions, outline)
    gaps = [r for r in first["records"] if r["値"]["検査"] == "すき間"]
    assert [r["値"]["差_mm2"] for r in gaps] == [5_000_000, 2_000_000]
    reread = compare_areas("F1", regions, outline, reread_failed=[gaps[0]["番号"]])
    q = reread["questions"][0]
    assert q["入力の型"] == "I2"
    assert q["差_mm2"] == 5_000_000
    assert gaps[0]["番号"] in q["頼った値"]
    assert next(r for r in reread["records"] if r["値"]["検査"] == "面積の和")["値"]["許す差_mm2"] == 500_000
    small = compare_areas("F1", [shape("a", ring(0, 990))], shape("o", ring(0, 1000)),
                          area_tol_pct=0, area_tol_m2=0.005)
    assert small["records"][0]["値"]["戻す手"] == "9-3"


def test_a_region_outside_the_outline_is_visible_even_when_gap_offsets_its_area():
    result = compare_areas("F1", [shape("a", ring(-10, 990))], shape("o", ring(0, 1000)))
    assert {r["値"]["検査"] for r in result["records"]} == {"外形の外", "すき間", "面積の和"}


def contact(label):
    return {"辺": [[0, 0], [0, 500]], "接する物": label}


@pytest.mark.parametrize("kind", ["梁", "柱", "壁", "床", "基礎", "階段"])
def test_end_count_uses_member_records_for_every_kind(kind):
    member = row("member", {"種類": kind}, **{"辺ごとの接する物": [
        contact("小口"), contact("柱-1"), contact("地盤"), contact("小口（何にも接しない）")
    ]})
    reported = row("report", {"部材の番号": "member", "小口の件数": 1})
    result = compare_open_ends([member], [reported])
    check = result["records"][0]
    assert check["値"]["小口の件数"] == 2
    assert check["値"]["不足の件数"] == 1
    assert check["頼った値"] == ["member", "report"]
    assert result["questions"][0]["入力の型"] == "I3"


def test_count_does_not_treat_unknown_or_missing_as_zero():
    members = [row("unknown", {}, **{"辺ごとの接する物": [contact("不明")]}), row("no-survey", {})]
    reported = [row("zero", {"部材の番号": "unknown", "小口の件数": 0}),
                row("extra", {"部材の番号": "other", "小口の件数": 1})]
    result = compare_open_ends(members, reported)
    by_member = {r["値"]["部材の番号"]: r for r in result["records"]}
    assert by_member["unknown"]["状態"] == "不明"
    assert by_member["unknown"]["値"]["不明の辺"] == [contact("不明")]
    assert by_member["unknown"]["値"]["小口の件数"] is None
    assert by_member["no-survey"]["値"]["小口の件数"] is None
    assert by_member["no-survey"]["値"]["帳票の件数"] is None
    assert by_member["other"]["値"]["帳票の件数"] == 1
    assert len(result["questions"]) == 3


def test_counts_cannot_cancel_across_members():
    members = [row("one", {}, **{"辺ごとの接する物": [contact("小口")]}),
               row("two", {}, **{"辺ごとの接する物": [contact("地盤")]})]
    reported = [row("missing", {"部材の番号": "one", "小口の件数": 0}),
                row("excess", {"部材の番号": "two", "小口の件数": 1})]
    rows = compare_open_ends(members, reported)["records"]
    assert [(r["値"]["不足の件数"], r["値"]["余分の件数"]) for r in rows] == [(1, 0), (0, 1)]


def test_exact_area_tolerance_in_square_metres_is_inclusive():
    result = compare_areas("F1", [shape("slab", ring(0, 700))], shape("outline", ring(0, 800)),
                           area_tol_pct=0, area_tol_m2=0.1)
    total = next(r for r in result["records"] if r["値"]["検査"] == "面積の和")
    assert total["確かめ"] == "通った"
    assert total["値"]["差_mm2"] == -100_000
    assert result["records"][0]["値"]["検査"] == "すき間"


def test_duplicate_member_and_unconfirmed_report_preserve_the_evidence():
    members = [row("member", {}, **{"辺ごとの接する物": [contact(kind)]})
               for kind in ("小口", "地盤")]
    reported = [row("draft", {"部材の番号": "member", "小口の件数": 1}, "不明")]
    check = compare_open_ends(members, reported)["records"][0]
    assert check["状態"] == "不明"
    assert check["値"]["小口の件数"] is None
    assert check["値"]["帳票の件数"] is None
    assert check["値"]["部材の記録の件数"] == 2
    assert check["値"]["確認する接触"] == [[contact("小口")], [contact("地盤")]]


def test_closed_outline_with_no_floor_regions_records_whole_gap_in_square_millimeters():
    result = compare_areas("F1", [], shape("outline", ring(0, 1000)))
    gap = next(row for row in result["records"] if row["値"]["検査"] == "すき間")
    assert gap["値"]["差_mm2"] == 1_000_000
    assert gap["値"]["戻す手"] == "9-3"
