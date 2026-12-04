"""第3段の照合と第5段の図別の線から支えを起こす。座標は合成の実寸 mm。"""
import pytest

from src.services.harness_v2 import support_tags


def crossing(x, y=0):
    return {"通り": {"X": str(x), "Y": str(y)}, "位置_mm": [x, y]}


def job(*, lines=(), grids=None):
    return {"番号": "plan-job", "図": "plan", "頁": "p1", "棟": None, "床の階": "基礎",
            "柱の階": "1階", "線": lines, "破線の根拠": {}, "頼った値": ["raw", "grid"],
            "土台": {"交点": grids if grids is not None else [crossing(0)]}}


def link(code="F73", xy=(40, 50), *, kind=None, section=None, state="確定"):
    observation = f"mark-{code}"
    return {"番号": observation + "-link", "状態": state, "出どころ": "人",
            "値": {"番号": observation, "符号": code, "種類": kind,
                  "棟": None, "図": "plan", "床の階": "基礎", "柱の階": "1階",
                  "位置_mm": {"X_mm": xy[0], "Y_mm": xy[1]}, "bbox_紙pt": [3, 4, 5, 6],
                  "断面": section, "断面の記録": "section-" + code if section else None},
            "頼った値": ["raw"], "問いの番号": "q-" + observation}


def shape(x=0, y=0, w=360, h=480):
    ring = [[x-w/2, y-h/2], [x+w/2, y-h/2], [x+w/2, y+h/2], [x-w/2, y+h/2]]
    return {"記録": f"outline-{x}-{w}", "外周_mm": ring, "断面_mm": sorted((w, h)), "原線": []}


def edges(contour):
    ring = contour["外周_mm"]
    return [(i, [*a, *b, 1, False, 0]) for i, (a, b) in enumerate(zip(ring, ring[1:]+ring[:1]))]


def test_unique_location_carries_line_section_and_human_evidence_and_merges_only_same_ring():
    match = shape(60, 35)
    separate = shape(60.5, 35)
    lines = edges(match)
    match["外周_mm"] = list(reversed(match["外周_mm"]))
    row = link(section={"幅_mm": 480, "せい_mm": 360})
    result = support_tags.build_support_tags(job(lines=lines), [row], contours=[match, separate])
    support, = result["候補"]
    value = support["値"]
    assert support["状態"] == "確定" and value["位置_mm"] == pytest.approx([60, 35])
    assert value["種類"] == "独立基礎" and value["通り"] == crossing(0)["通り"]
    assert value["探索結果"] == "一つ" and value["四角の数"] == 1
    assert sorted(map(tuple, value["外周_mm"])) == sorted(map(tuple, match["外周_mm"]))
    assert sorted(n for side in value["四辺の原線"] for n in side) == [0, 1, 2, 3]
    assert value["寸法の差_mm"] == pytest.approx([0, 0])
    assert value["断面の出どころ"] == "人"
    assert {"grid", "raw", "mark-F73", "mark-F73-link", "section-F73", match["記録"]} <= set(support["頼った値"])
    assert [r["輪郭"] for r in result["統合輪郭"]] == [match]
    assert result["残す輪郭"] == [separate]


def test_different_tags_on_one_crossing_and_missing_geometry():
    tags = [link(kind="基礎", section={"幅": 360, "せい": 480}), link("FP82", state="不明")]
    result = support_tags.build_support_tags(job(), tags)
    first, second = result["候補"]
    assert [r["値"]["種類"] for r in (first, second)] == ["独立基礎", "基礎の上の台"]
    assert first["値"]["探索結果"] == "見つからない" and first["理由"]
    assert second["値"]["探索結果"] == "断面の問いが先" and second["問いの番号"] == "q-mark-FP82"
    for r in (first, second):
        assert r["状態"] == "不明" and r["値"]["交点"] == crossing(0)
        assert r["値"]["位置_mm"] is None and r["値"]["外周_mm"] is None


@pytest.mark.parametrize("state,section", [("仮", {"幅_mm": 360, "せい_mm": 480}),
                                          ("確定", {"幅_mm": 360}), ("不明", None)])
def test_incomplete_section_does_not_search(monkeypatch, state, section):
    def forbidden(*args, **kwargs):
        pytest.fail("断面の問いが先の符号で線を探した")
    monkeypatch.setattr(support_tags, "find_section_rectangles", forbidden)
    result = support_tags.build_support_tags(job(), [link(section=section, state=state)])
    assert result["候補"][0]["値"]["探索結果"] == "断面の問いが先"


def test_multiple_rectangles_are_not_published_as_a_position():
    lines = edges(shape(-320)) + [(i+4, line) for i, line in edges(shape(320))]
    row, = support_tags.build_support_tags(job(lines=lines), [link(section={"幅_mm": 360, "せい_mm": 480})])["候補"]
    assert row["値"]["四角の数"] >= 2 and row["値"]["探索結果"] == "複数"
    assert row["値"]["位置_mm"] is None and row["値"]["外周_mm"] is None
    assert row["状態"] == "不明" and "複数" in row["理由"]


@pytest.mark.parametrize("xy,grids", [((1501, 0), [crossing(0)]),
                                      ((0, 0), [crossing(-50), crossing(50)]), ((0, 0), [])])
def test_unbound_or_tied_grid_is_recorded_separately(xy, grids):
    result = support_tags.build_support_tags(job(grids=grids), [link(xy=xy)])
    assert result["候補"] == []
    row, = result["交点待ち"]
    assert row["状態"] == "不明" and row["理由"] and row["値"]["交点"] is None


def test_grid_labels_other_figures_and_beams_are_outside_the_support_search():
    another = link("C83")
    another["値"]["図"] = "other-plan"
    rows = [link("X11"), link("FG74", kind="大梁"), another]
    result = support_tags.build_support_tags(job(), rows)
    assert result["候補"] == [] and result["交点待ち"] == []


def test_floor_figure_tie_keeps_tag_pending_even_if_it_has_a_coordinate():
    row = link()
    row["値"]["所属の保留"] = True
    result = support_tags.build_support_tags(job(), [row])
    assert result["候補"] == [] and "所属" in result["交点待ち"][0]["理由"]


def test_small_contour_cutoff_is_strict_and_the_reason_survives():
    small, threshold = shape(w=149.99), shape(w=150)
    result = support_tags.build_support_tags(job(), [], contours=[small, threshold])
    excluded, = result["除外輪郭"]
    assert excluded["輪郭"] == small and "短辺" in excluded["理由"]
    assert result["残す輪郭"] == [threshold]


def test_explicit_steel_column_is_not_promoted_by_its_prefix():
    rows = [link("C81", kind="鉄骨"), link("FP83")]
    result = support_tags.build_support_tags(job(), rows)
    assert [r["値"]["符号"] for r in result["候補"]] == ["FP83"]


def test_nearest_crossing_within_inclusive_limit_and_list_source():
    row = link(xy=(1500, 0), section={"幅": 400, "せい": 500})
    row["出どころ"] = "注記"
    support, = support_tags.build_support_tags(job(grids=[crossing(-20), crossing(0)]), [row])["候補"]
    assert support["値"]["交点"] == crossing(0)
    assert support["値"]["断面の出どころ"] == "注記"


def test_individual_short_edge_is_not_hidden_by_averaging_opposite_edges():
    trapezoid = {"外周_mm": [(0, 0), (149, 0), (151, 400), (0, 400)], "断面_mm": [150, 400]}
    result = support_tags.build_support_tags(job(), [], contours=[trapezoid])
    assert result["除外輪郭"][0]["輪郭"] == trapezoid


def test_confirmed_dashed_edge_depends_on_the_stage_four_proof():
    lines = edges(shape())
    lines[0][1][5] = True
    plan = job(lines=lines)
    plan["破線の根拠"] = {0: {"種類": "破線", "原線": [0], "出どころ": "原図の線種"}}
    row, = support_tags.build_support_tags(plan, [link(section={"幅_mm": 360, "奥行_mm": 480})])["候補"]
    assert row["状態"] == "確定"
    assert "plan-job-hidden-0" in row["頼った値"]
