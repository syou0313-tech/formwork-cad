"""図の分け方と縮尺の保留範囲を合成した図面で確かめる。"""

import pytest

from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s1_page_roles as s1
from src.services.harness_v2 import s2_foundation as foundation
from src.services.harness_v2 import s2_grid as grid
from src.services.harness_v2 import s2_spacing as spacing
from tests.test_harness_v2_s0 import _mixed_page, _ring, _word
from tests.test_harness_v2_s1 import fig, row, truth_page
from tests.test_harness_v2_s2_spacing import deferred, dim_h, dim_v, run, with_dims


def test_s0_keeps_a_verified_figure_scale_on_an_oversplit_page():
    raw, boxes = _mixed_page(oversplit=True)
    page = s0.page_figures(raw, boxes, "A3", "S0-test-p1")
    figures = {f["index"]: f for f in page["figures"]}
    main = figures[1]

    assert page["oversplit"]
    assert main["title"] and main["所属の保留"] == 0 and len(main["pairs"]) == 3
    assert main["decision"]["state"] == "確定"
    assert main["decision"]["mm_per_pt"] == pytest.approx(100 * s0.PT_MM, rel=0.001)
    assert main["check"]["checked"] == 3 and main["check"]["mismatched"] == 0
    assert not main["分け方の保留"]
    assert figures[6]["decision"]["state"] != "確定"


def _box(bounds, title=None):
    return {"bbox": bounds, "kind": "plan" if title else "untitled", "title": title, "title_bbox": None}


def _lines(raw, *coords):
    raw.segments.extend((*ends, 0.25, False, "#000") for ends in coords)


def test_title_block_with_scale_is_metadata_not_a_second_figure():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    main, title_block = (100, 100, 900, 700), (1000, 770, 1180, 835)
    _ring(raw, main)
    _lines(raw, (1000, 770, 1180, 770), (1000, 800, 1180, 800), (1000, 835, 1180, 835),
           (1000, 770, 1000, 835), (1070, 770, 1070, 835), (1180, 770, 1180, 835))
    raw.words.extend([_word("図名", 1010, 780), _word("1階伏図", 1080, 780),
                      _word("縮尺", 1010, 810), _word("1/100", 1080, 810)])
    page = s0.page_figures(raw, [_box(main, "1階伏図"), _box(title_block)], "A3", "S0-test-p1")

    assert page["title_block"]["状態"] == "一つ"
    assert page["title_block"]["縮尺"][0]["mm_per_pt"] == pytest.approx(100 * s0.PT_MM, rel=0.001)
    assert [f["index"] for f in page["figures"]] == [1]
    assert [b["index"] for b in page["blocks"]] == [2]


def test_axis_marker_and_legend_swatches_do_not_count_as_line_figures():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    main = (100, 100, 900, 650)
    marker = (30, 710, 85, 775)
    note = (840, 690, 1150, 800)
    legend = (880, 710, 1000, 780)
    _ring(raw, main)
    _lines(raw, (40, 760, 70, 760), (40, 760, 40, 730), (70, 760, 65, 757),
           (70, 760, 65, 763), (40, 730, 37, 735), (40, 730, 43, 735))
    _lines(raw, (840, 690, 1150, 690), (1150, 690, 1150, 800),
           (1150, 800, 840, 800), (840, 800, 840, 690))
    for y in (728, 746):
        _lines(raw, (892, y, 920, y), (892, y + 8, 920, y + 8),
               (892, y, 892, y + 8), (920, y, 920, y + 8),
               (892, y, 900, y + 8), (900, y, 908, y + 8), (908, y, 916, y + 8))
    raw.words.extend([_word("X", 74, 756), _word("Y", 37, 718), _word("凡例", 885, 713),
                      _word("仕上げA", 928, 728), _word("仕上げB", 928, 746), _word("施工注記", 850, 697)])
    boxes = [_box(main, "1階伏図"), _box(marker), _box(note), _box(legend)]
    page = s0.page_figures(raw, boxes, "A3", "S0-test-p1")

    assert [f["index"] for f in page["figures"]] == [1]
    assert not page["oversplit"]
    assert sum(page["owned"]["lines"].values()) + page["outside"]["lines"] == len(raw.segments)
    assert sum(page["owned"]["words"].values()) + page["outside"]["words"] == len(raw.words)
    note_owners = {b["number"] for b in page["blocks"]}
    assert page["owners"]["words"][2] in note_owners


def test_identified_keyplan_is_removed_before_oversplit_counting():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    main, keyplan, detail = (50, 50, 750, 680), (790, 510, 950, 630), (980, 100, 1140, 260)
    for box in (main, keyplan, detail):
        _ring(raw, box)
    raw.words.append(_word("キープラン", 800, 520))
    page = s0.page_figures(raw, [_box(main, "1階伏図"), _box(keyplan), _box(detail)], "A3", "S0-test-p1")

    assert [f["index"] for f in page["figures"]] == [1, 3]
    assert not page["oversplit"]
    (block,) = page["blocks"]
    assert block["index"] == 2 and block["block_kind"] == "キープラン"


def test_unresolved_untitled_drawing_asks_only_about_its_own_bounds():
    plan = fig(1, (50, 50, 400, 400), title="1階伏図", kind="plan", state="確定", scale=100)
    detail = fig(2, (750, 550, 1050, 750), lines=[(800, 600, 850, 650)])
    page = truth_page([plan, detail])
    result = s1.split_figures(page, row("床伏図・梁伏図"), "test.pdf", "abcdef123456")

    assert result["figures"][0]["読む"]
    assert result["figures"][0]["縮尺の状態"] == "確定"
    assert not result["figures"][1]["読む"]
    (question,) = result["questions"]
    assert question["範囲_pt"] == detail["bbox_pt"]
    assert result["figures"][1]["答え待ち"] == question["番号"]


def _s2_page(hold=None, *, notation=None):
    main = deferred(with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 90, 130, 2000),
                               dim_v(110, 80, 30, 3000)]))
    main.update({"title": "1階伏図", "所属の保留": 0,
                 "分け方": {"道": "枠", "結果": "割りすぎ", "分けられた": True, "保留": hold}})
    if notation:
        main["own_notes"] = [{"text": f"1/{notation}", "mm_per_pt": notation * s0.PT_MM}]
    raw = grid.figure_raw(main)
    raw.page, raw.size = 1, (1191.0, 842.0)
    page = truth_page([main, fig(2, (500, 50, 720, 300)), fig(3, (850, 50, 1100, 300))])
    page["split"] = {"結果": "割りすぎ", "線の図": 3, "図名": 1, "保留した図": int(bool(hold))}
    grids, spans = run(main)
    return main, raw, page, grids, spans


def test_s2_uses_owned_grid_evidence_while_a_page_warning_remains():
    main, raw, page, grids, spans = _s2_page()
    result = spacing.redecide_figure(main, grids, spans, {}, "p1", raw, page, require_raw=True)

    assert result["結果"] == "決まった" and result["縮尺"] == "1/100"
    assert result["figure"]["check"]["checked"] == 3
    assert result["figure"]["check"]["mismatched"] == 0
    assert result["figure"]["state"] == "確定" and not result["figure"]["deferred"]
    assert main["state"] == "不明" and page["split"]["結果"] == "割りすぎ"


@pytest.mark.parametrize(("hold", "notation"), [("図の境界が未決", None), (None, 200)],
                         ids=["unresolved-boundary", "conflicting-notation"])
def test_s2_keeps_figure_uncertain_if_its_own_foundation_conflicts(hold, notation):
    main, raw, page, grids, spans = _s2_page(hold, notation=notation)
    result = spacing.redecide_figure(main, grids, spans, {}, "p1", raw, page, require_raw=True)

    assert result["結果"] == "人に聞く"
    assert "1/100" in result["候補"][0] and "figure" not in result
    assert main["state"] == "不明"
    assert grid.data_scale(main)[2] is None


def test_manual_scale_cannot_close_a_figure_with_an_unresolved_boundary():
    main, raw, page, grids, spans = _s2_page("図の境界が未決")
    item = {"figure": main, "grids": grids, "spacings": spans}
    result = spacing.redecide_page("p1", [item], {}, raw, page, require_raw=True)
    answers = {main["deferred"]["組"]: {"分母": 100}}

    filled = foundation._scale_answers(page, raw, result, answers)

    assert not filled
    assert main["state"] == "不明" and grid.data_scale(main)[2] is None
    assert not any(q["状態"] == "閉じた" for q in result["questions"])


def test_rebuilt_and_original_regions_with_same_suffix_keep_distinct_owners():
    raw = s0.PageRaw(page=1, size=(100, 100))
    _lines(raw, (10, 10, 20, 10), (70, 70, 80, 70))
    page = {"figures": [{"number": "S0-p1-f1", "bbox_pt": [0, 0, 40, 40]},
                        {"number": "S1-p1-f2-h1-redo-f1", "bbox_pt": [60, 60, 90, 90]}]}
    owners = s0.page_owners(raw, page)
    assert owners["segments"] == ["S0-p1-f1", "S1-p1-f2-h1-redo-f1"]


def test_dimension_text_cannot_borrow_an_endpoint_owned_by_another_view():
    raw, boxes = _mixed_page(oversplit=True)
    endpoint = (117.0, 245.0, 123.0, 255.0)
    _ring(raw, endpoint)
    page = s0.page_figures(raw, [*boxes, _box(endpoint)], "A3", "S0-test-p1")

    main = page["figures"][0]
    assert main["所属の保留"] > 0
    assert main["decision"]["state"] == "不明"
    assert all(pair["line"][0] > endpoint[2] for pair in main["pairs"])


def test_adjacent_title_block_fields_do_not_make_an_untitled_line_figure():
    raw = s0.PageRaw(page=1, size=(1191.0, 842.0))
    main, left, right = (100, 100, 900, 700), (500, 775, 850, 835), (950, 775, 1180, 835)
    _ring(raw, main)
    _ring(raw, left)
    _ring(raw, right)
    raw.words += [_word("PROJECT", 550, 786), _word("DATE", 550, 808), _word("SCALE", 680, 808),
                  _word("1/100", 730, 808), _word("DRAWINGNAME", 970, 785), _word("1階伏図", 1030, 785),
                  _word("DWG.NO", 980, 807), _word("S-1", 1030, 807)]
    page = s0.page_figures(raw, [_box(main, "1階伏図"), _box(left), _box(right)], "A3", "S0-test-p1")
    assert page["title_block"]["状態"] == "一つ"
    assert [f["index"] for f in page["figures"]] == [1]
    assert [b["block_kind"] for b in page["blocks"]] == ["表題欄", "表題欄"]
