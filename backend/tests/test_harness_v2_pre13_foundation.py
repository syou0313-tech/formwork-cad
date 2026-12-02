"""Synthetic cases for the call conditions and human review at the foundation stage."""
import pytest

from src.services.harness_v2 import s0_intake as intake
from src.services.harness_v2 import s2_foundation as foundation
from src.services.harness_v2 import s2_notes as notes


def _pair(number, *, drawing="p1-plan", symbol="B1", pattern=(4, 2), line=0):
    return {
        "番号": number, "頁": "p1", "図": drawing, "種類": "破線", "2本線": True,
        "文字": [symbol], "模様_紙pt": pattern, "線": [line, line + 1],
        "線の端点_紙pt": [[[0, line], [24, line]], [[0, line + 1], [24, line + 1]]],
        "範囲_紙pt": [0, line, 24, line + 1],
    }


def _legend_answer(request):
    return {
        "意味": notes.HIDDEN,
        "2本線": True,
        "近くの符号": request["資料"]["文字"][0],
        "根拠": "破線が二本あり、符号がその間にある",
    }


def test_legend_agreement_keeps_hidden_lines_for_audit_without_calling():
    def unexpected_call(_request):
        pytest.fail("リストで裏づけた構造図の既定は照会しない")

    result = notes.read_legend([], [_pair("listed")], {"B1"}, unexpected_call)
    assert result["台帳"]["破線"]["出どころ"] == "既定から"
    assert result["questions"] == []
    assert result["棚"][0]["仮置き"]["使う段の手"] == "8-2"


def test_legend_groups_same_conflict_without_merging_different_patterns_or_drawings():
    pairs = [
        _pair("first", line=0), _pair("second", line=3),
        _pair("different-pattern", pattern=(2, 1), line=6),
        _pair("different-drawing", drawing="p1-section", line=9),
    ]
    requests = []

    def judge(request):
        requests.append(request)
        return _legend_answer(request)

    result = notes.read_legend([], pairs, set(), judge)
    assert len(requests) == 3
    assert [r["仮置き"]["最初の読み"]["線"] for r in result["棚"]] == [p["線"] for p in pairs]
    assert set(r["番号"] for r in result["records"]) >= {f"{pair['番号']}-2-11" for pair in pairs}


def test_legend_confirmation_updates_only_lines_in_the_answered_group():
    pairs = [_pair("first"), _pair("second", line=3), _pair("elsewhere", drawing="p1-other", line=6)]
    result = notes.read_legend([], pairs, set(), _legend_answer)
    first = next(row for row in result["records"] if row["番号"] == "first-2-11")
    foundation._apply_meaning_answers(result, {first["問いの番号"]: {"選んだ": notes.ACCEPT_MEANING}})
    states = {r["番号"]: r["状態"] for r in result["records"]}
    assert [states[f"{key}-2-11"] for key in ("first", "second", "elsewhere")] == ["確定", "確定", "仮"]


def _note_answer(request, kind="高さの既定"):
    return {"決まり": [{
        "種類": kind,
        "中身": {"対象": "梁", "値": "120", "単位": "mm"} if kind == "高さの既定" else {
            "対象": "", "値": "", "単位": None,
        },
        "範囲": "図の中",
        "原文": request["資料"]["原文"],
        "読み方の候補": [],
    }]}


def test_note_queries_each_distinct_context_and_keeps_every_occurrence():
    def note(number, figure="p2-plan", dimensions=(120,)):
        return {"番号": number, "頁": "p2", "図": figure, "原文": "梁天端は120 mm下げる。",
                "照合寸法_mm": dimensions}

    requests = []

    def judge(request):
        requests.append(request)
        return _note_answer(request)

    rows = [note("first"), note("identical"), note("different-dimensions", dimensions=(120, 180)),
            note("different-drawing", figure="p2-section")]
    result = notes.read_notes(rows, [], judge)
    assert len(requests) == 3
    linked = {r["番号"]: r["問いの番号"] for r in result["records"]}
    assert set(linked) == {f"{row['番号']}-2-11b" for row in rows}
    assert linked["first-2-11b"] == linked["identical-2-11b"]
    assert len(set(linked.values())) == 3


def test_unrelated_note_is_checked_as_text_without_claiming_nearby_dimensions():
    source = {"番号": "note", "頁": "p1", "原文": "仕上げは別途とする。",
              "近くにある寸法線": [{"寸法_mm": 120}]}
    result = notes.read_notes([source], [], lambda req: _note_answer(req, "関係しない"))
    assert result["records"][0]["値"]["行き先"] == "関係しない"
    assert result["records"][0]["状態"] == "仮"
    assert result["questions"] == []


@pytest.mark.parametrize("dictionary_hit", [False, True])
def test_standard_paragraph_excluded_by_meaning_keeps_its_own_shelf_route(dictionary_hit):
    paragraph = {"番号": "standard-text", "頁": "p2", "原文": "仕上げは別途とする。",
                 "段落": True, "棚": "shelf-standard", "標準図": True}
    calls = []

    def judge(request):
        calls.append(request)
        return _note_answer(request, "関係しない")

    dictionary = [{"種類": "注記", "言い回し": paragraph["原文"], "状態": "確定",
                   "意味": _note_answer({"資料": paragraph}, "関係しない")["決まり"][0]}] if dictionary_hit else []
    result = notes.read_notes([], [paragraph], judge, meanings=dictionary)
    assert len(calls) == (0 if dictionary_hit else 1)
    assert result["標準図"][0]["行き先"] == "関係しない"
    assert result["標準図"][0]["棚"] == "shelf-standard"
    assert result["records"][0]["状態"] == ("確定" if dictionary_hit else "仮")


def test_standard_text_blocks_inherit_local_drawing_scope_on_a_mixed_page():
    def block(number, text, attached_to=None):
        return {"number": number, "block_kind": "文字だけ", "attached_to": attached_to,
                "data": {"texts": [{"text": text, "bbox_mm": [0, 0, 12, 2], "dir": "h"}]}}

    page = {"page": 3, "figures": [{"number": "std", "数量に使う": False}], "blocks": [
        block("standard-caption", "仕上げは別途とする。", "std"),
        block("independent-note", "梁天端は120 mm下げる。"),
    ]}
    sources = notes.collect_notes([page], {}, [], page_roles={3: "特記仕様"})
    assert {item["図"] for item in sources["standards"]} == {"standard-caption"}
    assert {item["図"] for item in sources["annotations"]} == {"independent-note"}


def _scale_figure(number, denominator=None, *, printed=False):
    ratio = denominator * intake.PT_MM if denominator is not None else None
    return {
        "number": number, "index": number, "decision": {"state": "不明", "candidates": []},
        "own_notes": [{"mm_per_pt": ratio, "text": f"1/{denominator}"}] if printed else [],
        "sheet_notes": [],
        "pairs": [{"mm_per_pt": ratio, "value": ratio * 10, "span_pt": 10}] if ratio and not printed else [],
    }


def test_scale_groups_share_the_same_printed_denominator():
    result = intake.scale_question_groups([
        _scale_figure("a", 100, printed=True), _scale_figure("b", 100, printed=True),
        _scale_figure("c", 200, printed=True),
    ])
    assert [(group["denominator"], len(group["figures"])) for group in result] == [(100, 2), (200, 1)]


def test_unprinted_scales_with_conflicting_evidence_need_separate_answers():
    result = intake.scale_question_groups([
        _scale_figure("same-a", 100), _scale_figure("same-b", 100),
        _scale_figure("different", 200), _scale_figure("no-evidence"),
    ])
    assert [(group["denominator"], len(group["figures"])) for group in result] == [(100, 2), (200, 1), (None, 1)]


def test_foundation_reuses_the_upstream_boundary_question_without_creating_a_second():
    number = "p1-plan"
    upstream = {"番号": "boundary", "種類": "図の分け方", "図": [number], "状態": "開いている"}
    result = foundation.hold_figures(
        [{"figure": {"number": number}, "page": "p1", "grids": {}}],
        {number: {"読む": False, "答え待ち": upstream["番号"]}}, {}, {}, None, [upstream],
    )
    assert result["図"][number]["問い"] == upstream["番号"]
    assert result["records"][0]["問いの番号"] == upstream["番号"]
    assert result["questions"] == []


def test_foundation_does_not_reuse_an_unrelated_question_on_the_same_drawing():
    number = "p1-plan"
    unrelated = {"番号": "legend", "種類": "図の読み方", "手": "2-11",
                 "図": [number], "状態": "開いている"}
    result = foundation.hold_figures(
        [{"figure": {"number": number}, "page": "p1", "grids": {}}],
        {number: {"読む": True, "役目": "軸組図"}}, {}, {}, None, [unrelated],
    )
    assert len(result["questions"]) == 1
    scale_question = result["questions"][0]
    assert scale_question["入力の型"] == "I1"
    assert result["図"][number]["問い"] == scale_question["番号"]


def test_foundation_does_not_infer_a_list_conflict_before_the_list_is_available(monkeypatch):
    pair = _pair("hidden")
    unknown_line = {**pair, "番号": "chain-line", "種類": "二点鎖線", "2本線": False,
                    "文字": [], "線": [3], "線の端点_紙pt": [[[0, 3], [24, 3]]], "範囲_紙pt": [0, 3, 24, 3]}
    monkeypatch.setattr(notes, "collect_lines", lambda _: ([], [pair, unknown_line]))
    requested = []

    def judge(request):
        if request["型"] == "Q15":
            requested.append(request["資料"]["番号"])
            return {
                "意味": "通り芯・基準線", "2本線": request["資料"]["2本線"],
                "近くの符号": None, "根拠": "凡例に無い線種を確認した",
            }
        return None

    result = foundation.run_foundation({"pages": [{"page": 1}]}, {"pages": []}, judge=judge)
    assert requested == ["chain-line"]
    assert result["凡例"]["棚"][0]["仮置き"]["最初の読み"]["線"] == pair["線"]


def test_deferred_pair_is_rechecked_only_with_evidence_for_its_drawing():
    pair = _pair("pending")
    other = _pair("uncovered", drawing="p1-other")
    initial = notes.read_legend([], [pair, other], None, lambda _: pytest.fail("表の証拠を待つ"))
    requests = []

    def judge(request):
        requests.append(request)
        return _legend_answer(request)

    result = notes.recheck_legend(initial["符号待ち"], {
        pair["図"]: {"B1": {"有無": False, "記録": ["table-grid"]}},
    }, judge)
    assert len(requests) == 1
    assert result["records"][0]["頼った値"] == ["pending-2-11", "table-grid"]
    assert [row["番号"] for row in result["符号待ち"]] == ["uncovered"]


def test_s2_questions_group_by_page_and_reason_keep_each_input_and_prerequisite():
    first = {**foundation._issue("diagram-a", "p4", "I2", "境目の確かめ"), "前提の問い": ["page-role"]}
    second = foundation._issue("diagram-b", 4, "I2", "境目の確かめ")
    (group,) = foundation.group_questions([first, second], [])
    assert group["図"] == ["diagram-a", "diagram-b"]
    assert [q["番号"] for q in group["項目"]] == [first["番号"], second["番号"]]
    assert group["項目"][0]["前提の問い"] == ["page-role"]


def test_figure_role_answer_is_validated_and_preserves_its_author():
    question = {"番号": "Q-role", "種類": "頁の役目", "図": ["diagram"], "頁": 1,
                "候補": ["軸組図"], "入力の型": "I3", "状態": "開いている", "対象": "図"}
    roles = {"figures": {"diagram": {"記録番号": "split", "読む": False}}, "questions": [question]}
    assert foundation._answer_figure_roles(roles, [], {"Q-role": {"文字": "決められない"}}) == []
    assert question["状態"] == "開いている"
    (record,) = foundation._answer_figure_roles(roles, [], {
        "Q-role": {"選んだ": "軸組図", "答えた人": "開発用"},
    })
    assert roles["figures"]["diagram"]["役目"] == "軸組図"
    assert record["値"]["答えた人"] == "開発用"


def test_symbols_are_evidence_only_within_the_table_applicable_scope():
    from src.services.harness_v2 import s3_stage

    def scope(number, state="確定", applicable=None):
        return {"番号": number, "対象": "表の升目", "状態": state, "確かめ": "通った",
                "頼った値": [], "値": {"行": 2, "部材の種類": "梁", "適用図": applicable}}

    found = {"records": [scope("grid", applicable="p1-plan"),
                         {"番号": "proof", "対象": "梁", "状態": "仮", "頼った値": ["grid"],
                          "値": {"符号": "B2", "階": "2階"}}], "pages": []}
    waiting = [{"資料": {**_pair("checked", drawing=drawing), "階": [floor], "文字": ["B1", "B2"]}}
               for drawing, floor in [("p1-plan", "2階"), ("other", "3階")]]
    evidence = s3_stage._legend_symbol_evidence(waiting, found)
    assert evidence["p1-plan"] == {"B1": {"有無": False, "記録": ["grid"]},
                                  "B2": {"有無": True, "記録": ["proof"]}}
    assert evidence["other"] == {}


def test_equivalent_note_spelling_shares_call_and_keeps_exact_source_text():
    first = {"番号": "first", "頁": "p2", "図": "detail", "原文": "梁天端は120 mm下げる。",
             "照合寸法_mm": [120]}
    second = {**first, "番号": "second", "原文": "梁天端は１２０ｍｍ下げる。"}
    calls = []

    def judge(request):
        calls.append(request)
        return _note_answer(request)

    result = notes.read_notes([first, second], [], judge)
    assert len(calls) == 1
    assert [r["値"]["読み"][0]["原文"] for r in result["records"]] == [first["原文"], second["原文"]]
    assert result["records"][1]["AI の答え"]["決まり"][0]["原文"] == first["原文"]


def test_height_answer_still_leaves_an_auditable_replacement():
    record = {"問いの番号": "height", "値": None, "状態": "仮"}
    heights = {"questions": [{"番号": "height", "高さの既定候補": {"床にそろえる": ["床", 0]}, "棟": "a"}],
               "records": [record], "棟": {"a": {}}}
    foundation._apply_height_answers(heights, {"height": {"選んだ": "床にそろえる"}})
    assert record["差し替え"] == {"前の値": None, "前の状態": "仮"}
    assert heights["棟"]["a"]["梁天端の既定"]["床からの高さ_mm"] == 0


def test_split_scale_group_keeps_identifiers_of_unrelated_groups():
    first = _scale_figure("unprinted-a", 100)
    second = _scale_figure("unprinted-b", 200)
    printed = _scale_figure("printed", 300, printed=True)
    for row in (first, second, printed):
        row["deferred"] = {"決め直す手": "2-4b"}
    plans = intake.defer_groups([first, second, printed], "page", "p1")
    by_figure = {plan["図"][0]: plan["組"] for plan in plans}
    assert by_figure["printed"] == "Q-page-scale-g2"
    assert by_figure["unprinted-a"] == "Q-page-scale-g1"
    assert by_figure["unprinted-b"] != by_figure["unprinted-a"]


def test_local_note_waits_for_prerequisites_before_reaching_the_list():
    from src.services.harness_v2 import s3_stage

    notes = [{"番号": "local-note", "前提の問い": ["boundary"], "注記の範囲": True,
              "頁": "p1", "図": "attached", "原文": "無印はG1とする。"}]
    assert s3_stage._scoped_notes({"pages": []}, {"pages": []}, notes) == []


def test_figure_role_answer_can_restore_a_drawing_with_a_known_scale():
    question = {"番号": "Q-role", "種類": "頁の役目", "図": ["diagram"], "頁": 1,
                "候補": ["軸組図"], "入力の型": "I3", "状態": "開いている", "対象": "図"}
    roles = {"figures": {"diagram": {"記録番号": "split", "読む": False}}, "questions": [question]}
    figure = {"number": "diagram", "state": "確定", "scale_on_page": 100,
              "数量に使う": False, "no_scale": {"縮尺不要": True}}
    foundation._answer_figure_roles(roles, [{"page": 1, "figures": [figure]}], {"Q-role": {"選んだ": "軸組図"}})
    assert foundation.s1.foundation_scale_input(figure, roles["figures"]["diagram"])["数量に使う"]


def test_whole_note_dictionary_precedes_reinforcement_wording():
    original = "配筋は別紙による。梁側は増打ち120 mmとする。"
    source = {"番号": "mixed-note", "頁": "p2", "原文": original}
    meaning = _note_answer({"資料": source})["決まり"][0]
    dictionary = [{"種類": "注記", "言い回し": original, "意味": meaning, "状態": "確定"}]
    result = notes.read_notes([source], [], lambda _: pytest.fail("辞書で照合済み"), meanings=dictionary)
    assert result["records"][0]["値"]["行き先"] == "決まり"


def test_scale_recheck_splits_conflicting_recommendations_in_saved_intake_groups(monkeypatch):
    from src.services.harness_v2 import s2_spacing as spacing

    def recheck(figure, *args, **kwargs):
        return {"結果": "人に聞く", "理由": "縮尺を確かめる", "候補": [], "records": [],
                "検討した縮尺の分母": [figure["recommendation"]]}

    monkeypatch.setattr(spacing, "redecide_figure", recheck)
    inputs = [{"figure": {"number": name, "state": "不明", "recommendation": ratio,
                          "deferred": {"組": "Q-p1-scale-g1"}},
               "grids": {}, "spacings": {}} for name, ratio in (("a", 100), ("b", 100), ("c", 200))]
    got = spacing.redecide_page("p1", inputs, {}, plans=[{"組": "Q-p1-scale-g1", "案": 100}])
    assert [q["図"] for q in got["questions"]] == [["a", "b"], ["c"]]
    assert got["questions"][0]["番号"] == "Q-p1-scale-g1"


def test_foundation_adds_question_scope_without_changing_the_upstream_version(monkeypatch):
    from copy import deepcopy

    question = {"番号": "boundary", "種類": "図の分け方", "状態": "開いている", "頁": 1,
                "理由": "図の境目を確かめる", "入力の型": "I2"}
    upstream = {"pages": [], "questions": [question], "records": []}
    before = deepcopy(upstream)
    monkeypatch.setattr(foundation.s1, "foundation_inputs", lambda _: {
        "figures": {"diagram": {"読む": False, "答え待ち": "boundary"}}, "questions": [],
    })
    result = foundation.run_foundation({"pages": [{"page": 1, "figures": [{"number": "diagram"}]}]}, upstream)
    assert upstream == before
    assert next(q for q in result["questions"] if q["番号"] == "boundary")["図"] == ["diagram"]
