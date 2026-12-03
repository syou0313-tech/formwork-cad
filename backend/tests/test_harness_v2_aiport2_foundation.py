"""切り直した図と、線の凡例・別の標準図の一次資料を段の間で照合する。"""

from copy import deepcopy

import pytest

from src.services.harness_v2 import pipeline_ai, s0_intake as s0, s1_page_roles as s1
from src.services.harness_v2 import s2_foundation as foundation, s2_notes as notes, s2_spacing as spacing, s5_stage
from test_harness_v2_s0 import _mixed_page
from test_harness_v2_s1 import fig, row, truth_page
from test_harness_v2_s5 import foundation_plan


def test_note_reread_uses_the_referenced_standard_drawing_and_keeps_original_text():
    def drawing(number, kind, title, text):
        return {"number": number, "kind": kind, "title": title, "data": {
            "texts": [{"text": text, "dir": "h", "bbox_mm": [10, 10, 30, 15]}]}}
    text = "柱脚標準図による。"
    pages = [{"page": 1, "figures": [drawing("note", "注記", "施工注記", text)]},
             {"page": 2, "figures": [drawing("base", "detail", "柱脚標準図", "柱脚の納まり。")]},
             {"page": 3, "figures": [drawing("other", "detail", "壁端標準図", "壁端の納まり。")]}]
    source = notes.collect_notes(pages, {}, [])
    calls = []

    def judge(request):
        calls.append(pipeline_ai.stage_question("S2", request))
        return {"決まり": [{"種類": "高さの既定", "中身": {"対象": "柱", "値": "3", "単位": "mm"},
                            "範囲": "柱", "原文": text, "読み方の候補": []}]}

    notes.read_notes(source["annotations"], [], judge)
    first, reread = calls
    assert first.crops[0].page == 1
    assert reread.reread_crops[0].page == 2 and reread.reread_crops[0].box_pt
    assert reread.shown["原文"] == text
    assert reread.shown["別の標準図"]["図"] == "base"
    assert reread.shown["別の標準図"]["原文"] == "柱脚の納まり。"


@pytest.mark.parametrize("closed", [True, False])
def test_only_a_closed_unfilled_legend_outline_can_identify_a_support(closed):
    raw = s0.PageRaw(page=1, size=(150, 100))
    ring = [(5, 30), (25, 30), (25, 50), (5, 50), (5, 30)]
    raw.segments = [(*a, *b, .2, False, "black") for a, b in zip(ring, ring[1:])]
    if not closed:
        raw.segments.pop()
    raw.words = [{"text": "独立基礎", "bbox": [28, 37, 58, 43], "dir": "h", "size": 6}]
    region = {"number": "legend", "kind": "凡例", "data": s0.to_actual(raw, None, s0.PT_MM)}
    samples, observations = notes.collect_lines([{"figure": region, "page": "p1", "棟": "A"}])
    legend = notes.read_legend(samples, observations, set())["支えの凡例"]
    if not closed:
        assert not legend
        return
    record, = legend
    assert record["値"]["描き方"] == "線の四角" and len(record["値"]["原線"]) == 4
    args = foundation_plan()
    args[-1][1].words = []
    args[1]["pages"][0]["図"][0]["棟"] = "A"
    args[2]["支えの凡例"] = legend
    saved = s5_stage.run_stage(*args)
    assert len(saved["支え"]) == 2
    assert all(record["番号"] in support["頼った値"] for support in saved["支え"])


@pytest.mark.parametrize("same", [True, False])
def test_scale_answer_follows_the_owned_original_paper_evidence(same):
    raw, boxes = _mixed_page()
    box = boxes[5]["bbox"]  # 表記と輪郭のある図
    main = fig(1, box if same else [480, 480, 652, 652], title="B断面")
    if not same:
        raw.words.append({"text": "1/50", "bbox": [482, 485, 498, 494], "dir": "h", "size": 8})
    main["deferred"] = {"組": "Q-original-scale"}
    page = truth_page([main])
    page["deferred_groups"] = [{"組": "Q-original-scale", "図": [main["number"]]}]
    role = row("基礎伏図")
    db = s1.load_synonyms()
    split = s1.split_figures(page, role, "test.pdf", "tag", db)
    question, = split["questions"]
    replacement = [box[0]-1, box[1]-1, box[2]+1, box[3]+1]
    s1.apply_split_answers(split, role, "p1", db, {question["番号"]: {
        "選んだ": "分かれている（境目を示す）", "文字": "基礎伏図", "指した": [replacement]}},
        "人", {1: raw.size}, {"受けた": {}, "受けない": []})
    renewed = s1.recheck_drawn_regions(split, role, page, raw, db)
    target, = renewed["figures"]
    assert target["deferred"] and target["number"] != main["number"]
    stage = spacing.redecide_page("p1", [{"figure": target, "grids": {"groups": {}},
                                          "spacings": {"spacings": []}}], {}, raw, renewed,
                                 plans=renewed["deferred_groups"], require_raw=True)
    answer = {"Q-original-scale": {"分母": 30, "図": [main["number"]]}}
    result = foundation._scale_answers(deepcopy(renewed), raw, stage, answer)
    assert bool(result) is same
    if same:
        assert result[target["number"]]["figure"]["scale_on_page"] == 30
        assert stage["questions"][0]["引き継いだ縮尺の問い"] == "Q-original-scale"


def test_confirmed_meaning_of_an_unrecognised_rectangle_label_reaches_supports():
    sample = {"番号": "outline-1", "頁": "p1", "種類": "線の四角", "文字": ["特殊記号"],
              "棟": "A", "図": "legend", "線": [0, 1, 2, 3], "範囲_紙pt": [5, 30, 58, 50]}
    result = notes.read_legend([sample], [], set())
    assert not result["支えの凡例"]
    question, = result["questions"]
    foundation._apply_meaning_answers(result, {question["番号"]: {
        "選んだ": "どれでもない（入力する）", "文字": "柱"}})
    support, = result["支えの凡例"]
    assert support in result["records"] and support["出どころ"] == "人"
    assert support["値"]["種類"] == "柱" and support["値"]["棟"] == "A"
    assert support["頼った値"] == ["outline-1-2-11"]
