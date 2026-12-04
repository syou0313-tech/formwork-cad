"""符号と候補の線対を、顧客図面を使わず符号段の入口で確かめる。"""

import pytest

from src.services.harness_v2 import gates, s4_stage
from test_harness_v2_pre9_symbol_handoff import _overlapping_pairs, _unknown_judge
from test_harness_v2_s4 import fixture, line, mark


def _plan(strokes, *, words=None, width=200):
    args = fixture()
    truth, _, base, schedules, pages = args
    truth["pages"][0]["figures"][0]["bbox_pt"] = [0, 0, 3999, 2199]
    base["図の土台"]["渡す図"]["plan"]["通り芯_mm"] = {
        "X": {"X1": 0, "X2": 3000},
        "Y": {"Y1": 0, "Y2": 2000},
    }
    schedules["断面"][0]["値"]["断面"]["幅_mm"] = width
    raw = pages[1]
    raw.size = (4000, 2200)
    raw.words = words if words is not None else [mark("G1", x=1500, y=450)]
    raw.segments = strokes
    return args


def _pen(x, y, u, v, *, weight):
    return (*line(x, y, u, v)[:4], weight, False, "black")


def _sign(result):
    sign, = result["符号"]
    return sign, sign["値"]["線の絞り込み"]


def test_opening_strokes_outside_written_label_do_not_outrank_width():
    args = _plan(
        [_pen(0, 300, 3000, 300, weight=0.3), _pen(0, 500, 3000, 500, weight=0.3),
         line(0, 750, 3000, 750), line(0, 1100, 3000, 1100),
         _pen(1450, 630, 1500, 750, weight=0.1), _pen(1450, 630, 1500, 750, weight=0.1)],
        words=[{"text": "G1", "dir": "h", "bbox": [1420, 400, 1530, 500]}],
    )
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert sign["状態"] == "確定"
    assert sign["値"]["線の対"] == [0, 1]
    assert trace["選んだ条件"] == "リストの幅"
    opening = [item for candidate in trace["候補別の根拠"] for item in candidate["引出線"]
               if item["原線"] in (4, 5)]
    assert opening and all(not item["採用"] for item in opening)


def test_one_stroke_touching_multiple_pairs_leaves_other_width_candidate_available():
    args = _plan(
        [_pen(0, 300, 3000, 300, weight=0.3), _pen(0, 500, 3000, 500, weight=0.3),
         line(0, 700, 3000, 700), line(0, 850, 3000, 850), line(0, 1200, 3000, 1200),
         _pen(1500, 455, 1560, 700, weight=0.1)],
        words=[{"text": "G1", "dir": "h", "bbox": [1450, 440, 1550, 460]}],
    )
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert sign["状態"] == "確定"
    assert sign["値"]["線の対"] == [0, 1]
    assert trace["選んだ条件"] == "リストの幅"


@pytest.mark.parametrize("direction", ["v", "h"])
def test_unambiguous_pointer_can_point_across_the_written_text_direction(direction):
    args = _plan(
        [line(800, 0, 800, 1900), line(1000, 0, 1000, 1900),
         _pen(505, 1200, 800, 1250, weight=0.1),
         _pen(785, 1242, 800, 1250, weight=0.1),
         _pen(783, 1253, 800, 1250, weight=0.1)],
        words=[{"text": "G1", "dir": direction, "bbox": [450, 1180, 510, 1220]}],
    )
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert trace["選んだ条件"] == "引出線"
    assert sign["状態"] == "確定"
    assert sign["値"]["引出線の原線"] == [2]


def test_elbowed_pointer_keeps_both_strokes_and_reaches_its_target():
    args = _plan([
        line(0, 260, 3000, 260),
        line(0, 460, 3000, 460),
        _pen(0, 1120, 3000, 1120, weight=0.3),
        _pen(0, 1330, 3000, 1330, weight=0.3),
        _pen(1502, 450, 1710, 505, weight=0.1),
        _pen(1710, 505, 1730, 1120, weight=0.1),
    ])
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert sign["状態"] == "確定"
    assert sign["値"]["線の対"] == [2, 3]
    assert set(sign["値"]["引出線の原線"]) == {4, 5}
    assert trace["選んだ条件"] == "引出線"


def test_outside_search_pair_stays_traceable_without_confirming_position():
    args = _plan([line(0, 1180, 3000, 1180), line(0, 1380, 3000, 1380)])
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert sign["状態"] == "仮"
    assert not trace["候補"]
    matches = [item for item in trace["候補別の根拠"] if item["幅を照合"]]
    assert len(matches) == 1
    near_width, = matches
    assert near_width["近さ_mm"] > s4_stage.PICK_RADIUS_MM
    assert near_width["理由"]


def test_drawn_width_conflict_keeps_schedule_and_the_measured_pair():
    args = _plan([line(0, 330, 3000, 330), line(0, 570, 3000, 570)])
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert sign["状態"] == "仮"
    assert sign["値"]["断面の記録"] == "list"
    assert sign["問いの番号"]
    assert trace["照会前の幅_mm"] == [200]
    candidate, = trace["候補別の根拠"]
    assert candidate["幅_mm"] == 240
    assert candidate["幅を照合"] is False


@pytest.mark.parametrize("dash", [False, True], ids=["pen_weight", "dash_style"])
def test_same_width_parallel_lines_with_different_styles_have_evidence(dash):
    outer = (0, 550, 3000, 550, 0.2, True, "black") if dash else _pen(0, 550, 3000, 550, weight=0.3)
    args = _plan([line(0, 350, 3000, 350), outer])
    if dash:
        args[-1][1].line_dashes[1] = (3, 2)
    result = s4_stage.run_stage(*args)
    sign, _ = _sign(result)
    assert sign["状態"] != "確定"
    assert any(row["対象"] == "線の対の探索保留" and "線種" in row["値"]["候補"]["理由"]
               for row in result["records"])


def test_width_compatible_short_dash_runs_record_missing_overlap():
    left = [line(x, 350, x + 10, 350) for x in range(1300, 1450, 20)]
    right = [line(x, 550, x + 10, 550) for x in range(1550, 1700, 20)]
    result = s4_stage.run_stage(*_plan(left + right))
    sign, trace = _sign(result)
    assert sign["状態"] == "仮"
    assert not trace["候補"]
    runs = [row for row in result["records"] if row["対象"] == "伏図の破線"]
    assert {tuple(row["値"]["原線"]) for row in runs} == {tuple(range(8)), tuple(range(8, 16))}
    assert any(row["対象"] == "線の対の探索保留"
               and row["値"]["候補"]["幅_mm"] == 200
               and "重なり" in row["値"]["候補"]["理由"] for row in result["records"])


def test_unpaired_line_stays_as_evidence_without_inventing_opposite_edge():
    args = _plan([line(0, 350, 3000, 350)])
    result = s4_stage.run_stage(*args)
    sign, trace = _sign(result)
    assert sign["状態"] == "仮"
    assert sign["問いの番号"]
    assert not trace["候補"]
    assert any(row["対象"] == "線の対の探索保留" and row["値"]["原線"] == 0
               for row in result["records"])


def test_two_width_checked_pairs_without_interval_reach_q7_and_stay_provisional():
    args = _overlapping_pairs(with_section=True)
    args[2]["図の土台"]["渡す図"]["plan"]["通り芯_mm"]["X"] = {
        "X1": 0, "X2": 1000, "X3": 2000, "X4": 3000,
    }
    requests = []

    def judge(request):
        requests.append(request)
        return _unknown_judge(request)

    sign, trace = _sign(s4_stage.run_stage(*args, judge=judge))
    assert len(trace["候補"]) == 2
    assert all(not item["通り芯の区間"] for item in trace["候補別の根拠"])
    assert sign["状態"] == "仮"
    assert len(requests) == 1


def test_same_scope_case_distinct_symbols_do_not_share_section():
    args = _plan(
        [line(0, 350, 3000, 350), line(0, 550, 3000, 550),
         _pen(0, 1100, 3000, 1100, weight=0.3), _pen(0, 1500, 3000, 1500, weight=0.3)],
        words=[mark("B1", x=1500, y=450), mark("b1", x=1500, y=1300)],
    )
    section, = args[3]["断面"]
    args[3]["断面"] = [
        {**section, "番号": "upper", "値": {**section["値"], "符号": "B1", "原文の符号": "B1"}},
        {**section, "番号": "lower", "値": {**section["値"], "符号": "B1", "原文の符号": "b1",
                                      "断面": {"幅_mm": 400, "せい_mm": 500}}},
    ]
    rows = {row["値"]["原文"]: row for row in s4_stage.run_stage(*args)["符号"]}
    assert set(rows) == {"B1", "b1"}
    assert {raw: row["値"].get("断面の記録") for raw, row in rows.items()} == {"B1": "upper", "b1": "lower"}


def test_valid_human_choices_survive_conflict_on_pair_and_keep_ends_unconfirmed():
    args = _plan([line(0, 350, 3000, 350), line(0, 550, 3000, 550)],
                 words=[mark("G1", x=1000, y=450), mark("G1", x=2000, y=450)])
    initial = s4_stage.run_stage(*args)
    answers = {
        row["項目の問いの番号"]: {"選んだ": row["値"]["線の絞り込み"]["候補"][0]}
        for row in initial["符号"]
    }
    assert len(answers) == 2
    result = s4_stage.run_stage(*args, answers=answers)
    rows = result["符号"]
    assert len(rows) == 2 and all(row["状態"] == "仮" for row in rows)
    questions = {q["番号"]: q for bundle in result["questions"] for q in bundle.get("項目", (bundle,))}
    assert set(answers) <= questions.keys()
    for number, answer in answers.items():
        saved = questions[number].get("答え") or questions[number].get("競合した答え") or {}
        assert saved.get("選んだ") == answer["選んだ"]
    assert not result["スパン"]


def test_open_items_in_one_display_bundle_are_counted_individually():
    args = _plan([], words=[mark("G1", x=1000, y=450), mark("G1", x=2000, y=450)])
    result = s4_stage.run_stage(*args)
    assert len(result["符号"]) == 2
    assert result["gate"]["開いた問い"] == 2


def test_independent_clear_span_measurement_is_kept_while_section_waits():
    args = _plan([line(0, 350, 3000, 350), line(0, 550, 3000, 550)])
    section, = args[3]["断面"]
    section["状態"] = "仮"
    section["値"].update({
        "端部": {"幅_mm": 200, "せい_mm": 400}, "中央": {"幅_mm": 200, "せい_mm": 250},
        "端部の長さ_mm": 500,
    })
    result = s4_stage.run_stage(*args)
    sign, trace = _sign(result)
    assert sign["状態"] == "仮"
    assert len(trace["候補"]) == 1
    rows = [row for row in result["records"] if row["番号"].endswith("-span-" + trace["候補"][0])]
    row, = rows
    assert row["値"]["内法の長さ_mm"] == 3000
    assert (row["値"].get("端部・中央の長さ") or {}).get("中央の長さ_mm") == 2000
    assert row["状態"] != "確定"


def test_dimension_of_another_mark_does_not_confirm_new_section():
    other_dimension = mark("200×400", x=2500, y=1400)
    args = _plan(
        [line(0, 350, 3000, 350), line(0, 550, 3000, 550)],
        words=[mark("G1", x=1500, y=450), mark("G2", x=2500, y=1380), other_dimension],
    )
    args[3]["断面"] = []
    given = s4_stage.run_stage(*args)
    sign = next(r for r in given["符号"] if r["値"]["符号"] == "G1")
    question = sign.get("項目の問いの番号") or sign["問いの番号"]
    answer = {"選んだ": "どれでもない（入力する）", "文字": "G1",
              "断面": {"幅_mm": 200, "せい_mm": 400, "原文": other_dimension["text"],
                     "位置_紙pt": other_dimension["bbox"]}}
    result = s4_stage.run_stage(*args, answers={question: answer})
    assert not any(r["対象"] == "人が確かめた断面" for r in result["records"])


def test_missing_support_does_not_erase_applicable_default_note_from_pair_evidence():
    args = _plan(
        [line(0, 350, 3000, 350), line(0, 550, 3000, 550),
         _pen(0, 1100, 3000, 1100, weight=0.3), _pen(0, 1300, 3000, 1300, weight=0.3)],
    )
    args[3]["既定の部材"] = [{"番号": "default-note", "状態": "確定", "値": {
        "部材": "梁", "符号": "G1", "断面": None,
    }}]
    result = s4_stage.run_stage(*args)
    unlabelled, = [row for row in result["records"] if row["対象"] == "線の対の照合保留"]
    assert unlabelled["値"]["線の対"] == [2, 3]
    assert unlabelled["状態"] in ("仮", "不明")
    assert "default-note" in unlabelled["頼った値"]


def test_unlinked_thickness_measurement_cannot_confirm_just_by_repeating_the_answer():
    regions = [{"番号": "floor", "種類": "スラブ", "床の階": "1階", "図": "plan",
                "頁": "S-TEST", "bbox_mm": [0, 0, 100, 80]}]
    answer = {"寸法_mm": 180, "単位": "mm", "根拠": {
        "頁": "S-TEST", "bbox_紙pt": [500, 500, 510, 510], "照合値_mm": 180, "単位": "mm",
    }}
    result = s4_stage.run_stage(*fixture(), shapes=regions, answers={"Q-floor-thickness": answer})
    assert result["厚さ"]["floor"]["状態"] == "不明"
    assert any(q["番号"] == "Q-floor-thickness" and q["状態"] == "開いている" for q in result["questions"])


def test_review_traces_disagreeing_grid_placement_to_saved_foundation():
    args = _plan([line(0, 350, 3000, 350), line(0, 550, 3000, 550)])
    original = s4_stage.record("plan-foundation", "図の土台", {
        "通り芯_mm": {"X": {"X1": 0, "X2": 3500}, "Y": {"Y1": 0, "Y2": 2000}},
    }, "確定", "検算", "合成図の通り芯を検算した", "S-TEST")
    original["段"] = "S2"

    def reviewer(request):
        sign = next(row["行"] for row in request["表"] if "-word-" in row["行"])
        return {"ありえない": [
            {"行": sign, "数字": "3000", "合わない相手": "plan-foundation",
             "理由": "確定記録の第2通り芯の位置3500と引き渡した3000が違う"},
            {"行": sign, "数字": "9999", "合わない相手": "根拠なし", "理由": "再確認"},
        ]}

    result = s4_stage.run_stage(*args, prior_records=[original], reviewer=reviewer)
    review = next(row for row in result["records"] if row["番号"] == "S4-review")
    assert [row["確かめ"] for row in review["値"]] == ["通った", "未"]
    assert result["gate"]["門"] == gates.STOP


def test_normal_symbols_entry_passes_measurement_settings_and_manual_crop(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from PIL import Image
    from src.services.harness_v2 import manual_quantity, pipeline

    truth, roles, foundation, lists, pages = fixture()
    lists.update({"棚": [], "records": [], "gate": {}})
    before = {"S0": {"records": [], "gate": {}}, "S1": {**roles, "records": [], "gate": {}},
              "S2": {**foundation, "records": [], "gate": {}}, "S3": lists}
    ai = SimpleNamespace(for_stage=lambda *a, **k: None, render=lambda _: Image.new("RGB", (120, 110)),
                         sizes={1: (120, 110)})
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *a: pages)

    def verify(*args, crop_image, pick_radius, **kwargs):
        assert pick_radius == 420
        assert manual_quantity.png_crop(crop_image(1, [0, 0, 32, 32]))
        return {}

    monkeypatch.setattr(s4_stage, "run_stage", verify)
    pipeline._execute("S4", truth, b"", tmp_path / "source.pdf", None, before, ai, {}, None,
                      tmp_path, symbol_settings={"pick_radius": 420})


def test_lists_entry_reuses_only_applicable_confirmed_dictionary(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from src.services.harness_v2 import pipeline

    truth, roles, foundation, _, pages = fixture()
    foundation.update({"records": [], "gate": {}, "リストの注記の辞書": [{"言い回し": "基礎"}]})
    before = {"S0": {"records": [], "gate": {}}, "S1": {**roles, "records": [], "gate": {}}, "S2": foundation}
    confirmed = {"状態": "確定", "言い回し": "梁", "適用図": ["plan"], "根拠の記録": "accepted",
                 "問いの番号": "Q-note", "意味": {"対象外": True}}
    previous = {"意味の辞書": [confirmed, {**confirmed, "状態": "仮"}, {**confirmed, "適用図": []}],
                "records": [{"番号": "accepted", "状態": "確定"}], "人の答え": {"Q-note": {"選んだ": "対象外"}}}
    ai = SimpleNamespace(for_stage=lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_raw_pages", lambda *a: pages)

    def verify(*args, meanings, **kwargs):
        assert meanings == [*foundation["リストの注記の辞書"], confirmed]
        return {key: [] for key in ("gate", "records", "questions", "断面", "既定の部材", "照合",
                                   "帳票の段別測定", "棚", "意味の辞書", "凡例の再照合", "表の境界からの追跡")}

    monkeypatch.setattr(pipeline.s3, "run_stage", verify)
    pipeline._execute("S3", truth, b"", tmp_path / "source.pdf", None, before, ai, previous["人の答え"],
                      None, tmp_path, previous_result=previous)


def test_confirmed_note_reuse_retains_its_answer_and_record():
    from src.services.harness_v2 import s3_stage

    note = {"番号": "note", "頁": "test", "図": "plan", "原文": "床の厚さは別記"}
    first = s3_stage.read_defaults([note], [])
    question, = first["questions"]
    answer = {question["番号"]: {"選んだ": "既定の部材ではない"}}
    confirmed = s3_stage.read_defaults([note], [], answers=answer)
    learned, = confirmed["意味の辞書"]
    reused = s3_stage.read_defaults([note], [], answers=answer, meanings=[learned])
    assert reused["意味の辞書"] == [learned]
    assert reused["questions"][0]["状態"] == "閉じた"
    assert reused["records"][0]["番号"] == confirmed["records"][0]["番号"]

    other = s3_stage.read_defaults([{**note, "番号": "other"}], [], answers=answer, meanings=[learned])
    assert other["questions"][0]["状態"] == "開いている"


def test_adjacent_pair_cannot_use_a_dash_run_with_no_original_stroke_on_its_side():
    from test_harness_v2_s4 import span

    left = span("left", 0, 40, 100, 300)
    right = span("right", 60, 100, 100, 300)
    for pair in (left, right):
        pair.update({"線の番号": {0, 1}, "両側の線番号": (0, 1), "支えの記録": ["column"]})
    job = {"番号": "span", "線": [(20, None), (21, None)], "破線の根拠": {20: {
        "出どころ": "等間隔の線片", "線片ごとの端_mm": [[[50, 100], [58, 100]], [[63, 100], [80, 100]]],
    }}}
    adopted, _ = s4_stage._adjacent_matches(job, [right], [(left, "G1", "word")])
    assert not adopted


def test_list_cells_keep_case_distinct_records_before_the_symbol_stage():
    from test_harness_v2_s3 import run

    output = run([["符号", "B×D"], ["B1", "200×400"], ["b1", "300×500"]])
    sections = {row["値"]["原文の符号"]: row for row in output["sections"]}
    assert {key: row["値"]["断面"]["幅"] for key, row in sections.items()} == {"B1": 200, "b1": 300}
    assert len({row["番号"] for row in sections.values()}) == 2


def test_thickness_answer_uses_an_independent_in_region_measurement():
    area = {"番号": "floor", "種類": "スラブ", "床の階": "1階", "図": "plan",
            "頁": "S-TEST", "bbox_紙pt": [0, 0, 100, 80]}
    measurement = s4_stage.record("measured", "厚さの計測", {"図": "plan", "厚さ_mm": 180},
                                  "確定", "線", "測った厚さ", "S-TEST", box=[10, 10, 20, 20])
    answer = {"寸法_mm": 180, "単位": "mm", "根拠": {
        "頁": "S-TEST", "bbox_紙pt": [10, 10, 20, 20], "計測の記録": "measured", "単位": "mm",
    }}
    result = s4_stage.run_stage(*fixture(), shapes=[area], prior_records=[measurement],
                                answers={"Q-floor-thickness": answer})
    assert result["厚さ"]["floor"]["状態"] == "確定"
    assert "measured" in result["厚さ"]["floor"]["頼った値"]


def test_multiple_real_starts_leave_the_width_rule_in_charge():
    args = _plan([line(0, 230, 3000, 230), line(0, 430, 3000, 430),
                  _pen(0, 900, 3000, 900, weight=.3), _pen(0, 1110, 3000, 1110, weight=.3),
                  _pen(1490, 600, 1420, 430, weight=.1), _pen(1520, 600, 1710, 900, weight=.1)],
                 words=[{"text": "G1", "dir": "h", "bbox": [1480, 580, 1530, 620]}])
    args[3]["断面"][0]["値"]["断面"]["幅_mm"] = 180
    sign, trace = _sign(s4_stage.run_stage(*args))
    assert sign["値"]["線の対"] == [0, 1]
    assert trace["選んだ条件"] == "リストの幅"
    assert sum(not item["採用"] and "複数の引出線" in item["理由"]
               for candidate in trace["候補別の根拠"] for item in candidate["引出線"]) == 2


def test_q7_keeps_six_original_choices_after_person_chooses_another_pair():
    args = _overlapping_pairs(with_section=True)
    for i in range(5):
        y = 850 + i * 40
        weight = .3 + i * .1
        args[-1][1].segments.extend([_pen(0, y, 3000, y, weight=weight), _pen(0, y+200, 3000, y+200, weight=weight)])
    result = s4_stage.run_stage(*args, judge=_unknown_judge)
    sign, trace = _sign(result)
    q = next(q for q in result["questions"] if q["番号"] == sign["問いの番号"])
    outside_final, = [row for row in q["線の候補"] if row["候補"] not in trace["候補"]]
    revised, revised_trace = _sign(s4_stage.run_stage(
        *args, judge=_unknown_judge, answers={q["番号"]: {"選んだ": outside_final["候補"]}},
    ))
    assert revised["状態"] == "確定"
    assert revised["値"]["線の対"] == outside_final["線の対"]
    assert len(revised_trace["候補"]) == 7
    assert revised_trace["照会前の対の数"] == 6
