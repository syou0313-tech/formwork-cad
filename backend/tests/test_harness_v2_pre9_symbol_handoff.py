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


@pytest.mark.parametrize("diagonal", [False, True])
def test_fragmented_hidden_beam_hands_off_the_whole_lines_with_original_numbers(diagonal):
    args = fixture()
    raw = args[-1][1]
    handoff = args[2]["図の土台"]["渡す図"]["plan"]
    handoff["縮尺_mm_per_紙pt"] = 100
    handoff["通り芯_mm"] = {"X": {"X1": 0, "X2": 3000}, "Y": {"Y1": 2000, "Y2": 8000}}
    args[3]["断面"][0]["値"]["断面"]["幅_mm"] = 400
    slope = 1 if diagonal else 0
    separation = 4 * (2 ** 0.5 if diagonal else 1)
    raw.words = [mark("G1", x=15, y=23 + 15 * slope)]
    raw.segments = [
        line(x + 2, y + (x + 2) * slope, x, y + x * slope)
        for x in range(0, 30, 4) for y in (20, 20 + separation)
    ]

    symbols = s4_stage.run_stage(*args)
    supports = s5_stage.run_stage(*args[:4], symbols, args[-1])
    beam, = supports["梁"]
    provenance = beam["値"]["線ごとの原線"]
    assert [p["種類"] for p in provenance] == ["破線", "破線"]
    assert {tuple(sorted(p["原線"])) for p in provenance} == {
        tuple(range(0, 16, 2)), tuple(range(1, 16, 2))
    }
    for p in provenance:
        assert any(r["番号"] == p["記録"] for r in symbols["records"])
    shared_x = 3000 - (separation * 50 if diagonal else 0)
    assert [abs(end[0] - start[0]) for start, end in beam["値"]["線の端_mm"]] == pytest.approx(
        [shared_x] * 2, abs=0.1)
    assert all(abs(end[0] - start[0]) == 3000 for start, end in (p["線の端_mm"] for p in provenance))
    assert all(not s[5] for s in raw.segments)


def test_leader_candidate_preserves_tip_direction_and_width_rejection():
    args = fixture()
    raw = args[-1][1]
    args[3]["断面"][0]["値"]["断面"]["幅_mm"] = 45
    raw.words = [{"text": "G1", "dir": "h", "bbox": [25, 3, 26, 4]}]
    raw.segments.append(line(25, 5, 31, 48))
    result = s4_stage.run_stage(*args)
    sign, = result["符号"]
    assert sign["状態"] == "仮"
    candidate, = sign["値"]["線の絞り込み"]["候補別の根拠"]
    leader, = [r for r in candidate["引出線"] if r["原線"] == 2]
    assert leader["先端_mm"] == (31, 48)
    assert 0 < leader["向き_deg"] < 180
    assert "幅" in candidate["理由"]
    assert candidate["記録"] in {r["番号"] for r in result["records"]}
    assert not s5_stage._beam_sources(result)[0]["値"].get("線の端_mm")


def test_unverified_beam_lines_do_not_propose_support_faces_or_q8(monkeypatch):
    def unexpected(*_):
        raise AssertionError("仮の線の対で支えを探した")

    monkeypatch.setattr(s5_stage, "_fit_faces", unexpected)
    beam = {"番号": "unverified", "状態": "仮", "問いの番号": "Q-symbol",
            "値": {"線の端_mm": [[(0, 0), (300, 0)], [(0, 20), (300, 20)]]},
            "根拠の位置": {"頁": "plan"}}
    s5_stage._group_supports([], [beam], {}, unexpected)
    row, issue = s5_stage._join_beam(beam, unexpected, {}, {})
    assert not issue
    assert row["値"]["先に確かめる問い"] == ["Q-symbol"]


def test_shared_candidate_references_both_labels_and_keeps_both_questions():
    args = _overlapping_pairs(with_section=True)
    args[-1][1].words = [mark("G1", x=1480, y=500), mark("G1", x=1520, y=500)]
    result = s4_stage.run_stage(*args, judge=_unknown_judge)
    assert len(s5_stage._beam_sources(result)) == 2
    signs = {sign["番号"] for sign in result["符号"]}
    pairs = [row for row in result["records"] if row["対象"] == "線の対の照合保留"]
    assert len(pairs) == 2
    for pair in pairs:
        assert set(pair["値"]["候補の札"]) == signs
        assert set(pair["値"]["先に確かめる問い"]) == {sign["問いの番号"] for sign in result["符号"]}
        assert all(pair["番号"] in {c["記録"] for c in sign["値"]["線の絞り込み"]["候補別の根拠"]}
                   for sign in result["符号"])


def test_beam_and_wall_with_the_same_pair_keep_the_beam_on_hold():
    args = fixture()
    args[-1][1].words.append(mark("W1", x=30))
    args[3]["断面"].append({"番号": "wall", "状態": "確定", "値": {
        "符号": "W1", "部材の種類": "壁", "階": None, "断面": {"厚さ_mm": 10}}})
    result = s4_stage.run_stage(*args)
    beam, = s5_stage._beam_sources(result)
    assert beam["状態"] == "仮"
    assert beam["問いの番号"]
    assert not beam["値"].get("線の端_mm")


def test_hidden_lines_keep_unselected_parts_apart_and_original_dash_styles():
    from src.services.harness_v2 import plan_strokes, s0_intake

    raw = s0_intake.PageRaw(page=1, size=(120, 100),
                           segments=[line(x, 10, x + 2, 10) for x in range(0, 24, 4)]
                           + [(0, y, 100, y, 0.2, True, "black") for y in (20, 30)])
    raw.line_dashes.update({6: (3, 2), 7: (9, 2, 1, 2)})
    segments, proof = plan_strokes.join_plan_strokes(
        raw, {0, 2, 3, 4, 5, 6, 7}, plan_strokes.fragment_groups(raw), lambda point: point)
    assert [number for number, _ in segments] == [2, 6, 7]
    assert proof[0]["図の境界で保留"]
    assert proof[2]["原線"] == [2, 3, 4, 5]
    assert proof[6]["出どころ"] == "原図の線種"
    assert 7 not in proof


def test_verified_lines_are_checked_even_while_the_span_lengths_wait(monkeypatch):
    seen = []

    def fit(beam, candidates):
        seen.append(beam["番号"])
        return [], []

    monkeypatch.setattr(s5_stage, "_fit_faces", fit)
    beam = {"番号": "checked-lines", "状態": "仮", "問いの番号": "Q-length",
            "値": {"線の照合済み": True, "線の端_mm": [[(0, 0), (300, 0)], [(0, 20), (300, 20)]]},
            "根拠の位置": {"頁": "plan"}}
    s5_stage._group_supports([], [beam], {}, None)
    row, issue = s5_stage._join_beam(beam, None, {}, {})
    assert seen == ["checked-lines", "checked-lines"]
    assert not issue
    assert row["状態"] == "仮" and row["問いの番号"] == "Q-length"


def test_fragment_run_keeps_end_pieces_that_have_the_same_gap_but_a_different_length():
    from src.services.harness_v2 import plan_strokes, s0_intake

    points = [(0, 2.4), *((x + 0.4, x + 2.4) for x in range(4, 25, 4)), (28.4, 29.4)]
    raw = s0_intake.PageRaw(page=1, size=(120, 100),
                           segments=[line(a, 10, b, 10) for a, b in points])
    base = s0_intake.fragment_dash_patterns(raw.segments)
    assert 0 not in base and len(points) - 1 not in base
    lines, proof = plan_strokes.join_plan_strokes(
        raw, set(range(len(points))), plan_strokes.fragment_groups(raw), lambda p: p)
    (_, rail), = lines
    assert rail[:4] == (0, 10, 29.4, 10)
    evidence, = proof.values()
    assert evidence["原線"] == list(range(len(points)))


def test_beam_and_wall_questions_with_one_group_number_keep_all_answer_targets():
    args = fixture()
    raw = args[-1][1]
    raw.words = [mark("G1", x=20), mark("G1", x=40), mark("W1", x=60), mark("W1", x=80)]
    raw.segments = []
    args[3]["断面"].append({"番号": "wall", "状態": "確定", "値": {
        "符号": "W1", "部材の種類": "壁", "階": None, "断面": {"厚さ_mm": 10}}})
    result = s4_stage.run_stage(*args)
    group, = [q for q in result["questions"] if q.get("項目")]
    assert len(group["項目"]) == 4
    assert set(group["反映先"]) == {row["番号"] for row in result["符号"]}
    assert {q["番号"] for q in group["項目"]} == {row["項目の問いの番号"] for row in result["符号"]}


def test_end_piece_that_matches_two_runs_is_kept_out_of_the_rails():
    from src.services.harness_v2 import plan_strokes, s0_intake

    points = [(x, x + 2) for x in range(0, 17, 4)] + [(20, 21)] + [(x, x + 2) for x in range(23, 40, 4)]
    raw = s0_intake.PageRaw(page=1, size=(120, 100),
                           segments=[line(a, 10, b, 10) for a, b in points])
    rails, proof = plan_strokes.join_plan_strokes(
        raw, set(range(len(points))), plan_strokes.fragment_groups(raw), lambda p: p)
    assert [rail for rail, _ in rails] == [0, 6]
    assert proof[5]["原線"] == [5]
    assert proof[5]["保留の理由"] == "複数の破線の並びに続く線片"
