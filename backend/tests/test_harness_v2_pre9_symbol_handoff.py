"""4-2〜5-門の境界を顧客図面を使わずに再現する。"""

import pytest

from src.services.harness_v2 import s4_geometry, s4_stage, s5_stage
from test_harness_v2_s4 import fixture, line, mark


def _overlapping_pairs(*, with_section):
    truth, roles, base, sections, pages = fixture()
    truth["pages"][0]["figures"][0]["bbox_pt"] = [0, 0, 3999, 2199]
    handoff = base["図の土台"]["渡す図"]["plan"]
    handoff["通り芯_mm"] = {"X": {"X1": 0, "X2": 3000}, "Y": {"Y0": 0, "Y1": 500, "Y2": 1800}}
    raw = pages[1]
    raw.size = (4000, 2200)
    raw.words = [mark("G1", x=1500, y=500)]
    raw.segments = [line(0, 300, 1600, 300), line(0, 500, 3000, 500), line(1400, 700, 3000, 700)]
    if with_section:
        sections["断面"][0]["値"]["断面"]["幅_mm"] = 200
    else:
        sections["断面"] = []
    return truth, roles, base, sections, pages


def _unknown_judge(request):
    assert request["型"] == "Q7"
    assert len(request["重ねる線"]) == 2
    return {"答え": "不明", "根拠": "同じ原線を使う両候補を区別できない"}


def test_pre9_two_width_checked_pairs_keep_one_question_with_both_alternatives():
    result = s4_stage.run_stage(*_overlapping_pairs(with_section=True), judge=_unknown_judge)
    sign, = result["符号"]
    assert sign["状態"] == "仮"
    assert len(sign["値"]["線の絞り込み"]["候補"]) == 2
    question, = [q for q in result["questions"] if q["番号"] == sign["問いの番号"]]
    assert {r["候補"] for r in question["線の候補"]} == set(sign["値"]["線の絞り込み"]["候補"])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="幅の根拠が空でも二組残ると Q7 を呼び、どちらを選んでも検算で落ちる")
def test_pre9_two_pairs_without_schedule_width_wait_for_the_section_before_q7():
    requests = []

    def judge(request):
        requests.append(request)
        return _unknown_judge(request)

    result = s4_stage.run_stage(*_overlapping_pairs(with_section=False), judge=judge)
    sign, = result["符号"]
    assert sign["状態"] == "仮"
    assert sign["問いの番号"]
    assert requests == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="同じ札に属する競合候補を一組に包まず、候補ごとに支えの段の分母に足す")
def test_pre9_one_unresolved_sign_contributes_one_beam_to_the_support_gate():
    truth, roles, base, sections, pages = _overlapping_pairs(with_section=True)
    symbols = s4_stage.run_stage(truth, roles, base, sections, pages, judge=_unknown_judge)
    assert len(symbols["符号"][0]["値"]["線の絞り込み"]["候補"]) == 2
    support = s5_stage.run_stage(truth, roles, base, sections, symbols, pages)
    assert len(support["梁"]) == 1
    beam, = support["梁"]
    assert beam["状態"] == "仮"
    assert beam["値"]["先に確かめる問い"] == [symbols["符号"][0]["問いの番号"]]


def test_pre9_an_unlabelled_verified_span_still_counts_as_a_beam():
    value = {
        "図": "plan", "床の階": "1階", "符号": "G1",
        "線の端_mm": [[(0, 0), (3000, 0)], [(0, 200), (3000, 200)]],
        "決めた道": "隣から",
    }
    beam = s4_stage.record("independent-span", "梁のスパン", value, "確定", "線", "同じ二本線が続く", "plan")
    assert s5_stage._beam_sources({"スパン": [beam], "符号": []}) == [beam]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="線端が柱面にちょうど接すると切断の対象外となり、両端の柱面の参照を失う")
def test_pre9_rails_terminating_on_two_verified_column_faces_keep_both_refs():
    grids = {"X": {"X1": 0, "X2": 3000}, "Y": {"Y1": 500, "Y2": 1800}}
    supports = [
        {"番号": "left", "bbox_mm": [-200, 200, 200, 800]},
        {"番号": "right", "bbox_mm": [2800, 200, 3200, 800]},
    ]
    span, = s4_geometry.find_spans([line(200, y, 2800, y) for y in (400, 600)], grids, supports)
    assert span["範囲"] == (200, 2800)
    assert span["支えの記録"] == ["left", "right"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="途中に柱面の無い通り芯をまたぐ梁も、隣接する二通りで収まらず区間が消える")
def test_pre9_verified_ends_define_one_interval_across_an_intermediate_grid():
    grids = {"X": {"X1": 0, "X2": 1500, "X3": 3000}, "Y": {"Y1": 500, "Y2": 1800}}
    supports = [
        {"番号": "left", "bbox_mm": [-200, 200, 200, 800]},
        {"番号": "right", "bbox_mm": [2800, 200, 3200, 800]},
    ]
    span, = s4_geometry.find_spans([line(0, y, 3000, y) for y in (400, 600)], grids, supports)
    assert span["支えの記録"] == ["left", "right"]
    assert span["通り芯の区間"] == {"X": ["X1", "X3"], "Y": ["Y1"]}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="幅だけで探索に残った符号なしの線の組まで梁として渡す")
def test_pre9_width_only_unlabelled_pairs_stay_in_evidence_until_beam_identity_is_known():
    truth, roles, base, sections, pages = _overlapping_pairs(with_section=True)
    pages[1].words = []
    result = s4_stage.run_stage(truth, roles, base, sections, pages)
    pair_evidence = [
        row for row in result["records"]
        if row["状態"] in ("仮", "不明") and row["値"].get("線の対")
    ]
    assert len(pair_evidence) >= 2
    assert s5_stage._beam_sources(result) == []
