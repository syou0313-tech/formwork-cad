"""支えの不足と梁端の問いの扱いを合成記録で確かめる。"""

import pytest

from src.services.harness_v2 import gates, s5_stage, s6_stage
from test_harness_v2_s5 import foundation_plan
from test_harness_v2_s6 import ring


JOB = {"図": "図1", "棟": "棟1", "床の階": "1階", "頁": "図番1", "頁番号": 1, "土台": {"通り芯_mm": {}}}


def beam(*, state="確定", width_on_paper=190, written=980, question=None):
    return s5_stage.record(
        "梁1", "梁端と支えの照合",
        {
            "図": JOB["図"], "床の階": JOB["床の階"], "符号": "B1",
            "線の端_mm": [[(0, 0), (1000, 0)], [(0, width_on_paper), (1000, width_on_paper)]],
            "寸法の記録": "長さ1", "寸法の文字_mm": written,
        },
        state, "線", "試験用の線の対", JOB, box=[0, 0, 100, 20], refs=["断面1"], question=question,
    )


def section(width):
    return {"番号": "断面1", "状態": "確定", "値": {"断面": {"幅_mm": width}}}


def column(number, bounds):
    return s5_stage.record(number, "交点の支え", {"種類": "柱", "外周_mm": ring(*bounds)},
                           "確定", "線", "試験用の支え", JOB)


@pytest.mark.parametrize(("missing", "expected_calls"), [("断面", 2), ("反対側を持つ梁", 1)])
def test_5_2_asks_before_dimension_and_beam_checks_and_keeps_the_unresolved_support(missing, expected_calls):
    _, _, _, lists, symbols, raw = inputs = foundation_plan()
    raw[1].words.pop(0)
    if missing == "断面":
        lists["断面"] = []
    else:
        symbols["スパン"] = []
    calls = []

    def judge(request):
        calls.append(request["型"])
        return {"種類": "不明", "近くの文字": " ".join(request["周辺の文字"]), "根拠": "合成図"}

    result = s5_stage.run_stage(*inputs, judge=judge)
    assert len(result["支え"]) == 2
    support = result["支え"][0]
    assert support["状態"] == "不明" and support["値"]["種類"] is None
    assert support["AI の問い"]["状態"] == "人の確認待ち"
    assert support["AI の試行"][0]["答え"]["種類"] == "不明"
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert calls == ["Q8"] * expected_calls


def test_5_gate_names_the_pending_beam_source_as_a_cause():
    source = beam(state="仮", question="Q-線の対")
    row, issue = s5_stage._join_beam(source, lambda *_: [], {}, {})
    gate, _ = s5_stage.exit_gate([row], [row], [], {})
    assert issue is None
    assert row["問いの番号"] == "Q-線の対"
    assert gate[s5_stage.EXIT] == [0, 1]
    assert gate["門"] == gates.PROVISIONAL
    assert dict(gate["後で詰める"]).get("上流の梁の線・符号が未確定") == 1


@pytest.mark.parametrize("width", [None, 190])
def test_6_3_empty_end_choices_wait_for_the_upstream_question(width):
    source = beam(state="仮", question="Q-上流の梁")
    row, questions = s6_stage._beam(source, [], [], JOB, [section(width)] if width else [], [], [], None, {})
    assert row["状態"] == "仮"
    assert row["値"]["両端の接続"] == [None, None]
    assert source["番号"] in row["頼った値"]
    assert row["問いの番号"] == source["問いの番号"]
    assert questions == []


def test_6_3_uses_the_verified_section_width_against_the_column_face():
    source = beam()
    left = column("狭い柱", (-50, -2, 5, 192))
    right = column("右の柱", (995, -50, 1050, 300))
    cross = {**beam(), "番号": "直交梁"}
    cross["値"].update({"線の端_mm": [[(-40, -50), (-40, 300)], [(15, -50), (15, 300)]], "向き_deg": 90})
    row, _ = s6_stage._beam(source, [cross], [left, right], JOB, [section(200)], [], [], None, {})
    assert row["値"]["幅の照合"] is True
    assert row["値"]["両端の接続"] == ["直交梁", "右の柱"]
    assert row["値"]["長さ_mm"] == 980
    assert row["状態"] == "確定"


def test_6_3_accepts_one_pair_of_local_end_choices_and_rechecks_length():
    source = beam(written=980)
    columns = [
        column("左1", (-50, -50, 10, 220)), column("左2", (-50, -50, 60, 220)),
        column("右1", (990, -50, 1050, 220)), column("右2", (960, -50, 1050, 220)),
    ]

    def read(answers):
        return s6_stage._beam(source, [], columns, JOB, [section(190)], [], [], None, answers)

    provisional, questions = read({})
    assert provisional["状態"] == "仮"
    assert len(questions) == 1
    number = questions[0]["番号"]
    rejected, _ = read({number: {"始端": "左2", "終端": "右2"}})
    assert rejected["状態"] == "仮"
    accepted, closed = read({number: {"始端": "左1", "終端": "右1"}})
    assert len(closed) == 1 and closed[0]["状態"] == "閉じた"
    assert accepted["値"]["両端の接続"] == ["左1", "右1"]
    assert accepted["値"]["長さ_mm"] == 980 and accepted["状態"] == "確定"


def test_5_preserves_geometric_faces_without_confirming_the_unresolved_beam():
    source = beam(state="仮", question="Q-上流の梁")
    left = column("左", (-40, -20, 10, 220))
    right = column("右", (990, -20, 1040, 220))
    find = s5_stage.geometry.nearby_index([left, right])
    row, issue = s5_stage._join_beam(source, find, {s5_stage._scope_key(source["値"]): JOB}, {})
    assert issue is None
    assert row["状態"] == "仮"
    assert row["値"]["内法の長さ_mm"] is None
    assert row["値"]["支えの面の観測"]["両端の支え"] == {"始端": "左", "終端": "右"}
    assert row["値"]["支えの面の観測"]["内法の長さ_mm"] == 980


def test_6_preserves_a_length_check_against_the_selected_faces():
    source = beam(written=None)
    left = column("左", (-40, -20, 80, 220))
    right = column("右", (920, -20, 1040, 220))
    dimensions = [{"記録": "面間寸法", "寸法_mm": 840, "端_mm": [[80, -50], [920, -50]]}]
    row, _ = s6_stage._beam(source, [], [left, right], JOB, [section(190)], [], dimensions, None, {})
    assert row["状態"] == "確定"
    assert row["値"]["長さ_mm"] == 840 and "面間寸法" in row["頼った値"]


def test_6_bundles_page_questions_and_preserves_each_input_and_record():
    first = s6_stage._question("a", "6-3", JOB, "面を確認", "面が未確定", options=["柱甲"], form="I3")
    second = s6_stage._question("b", "6-3", JOB, "面を確認", "面が未確定", options=["柱乙"], form="I3")
    other_page = s6_stage._question("c", "6-3", {**JOB, "頁番号": 2}, "面を確認", "面が未確定", form="I3")
    closed = {**first, "番号": "Q-済", "状態": "閉じた"}
    records = [
        s6_stage.make_record(n, "6-3", "梁の形", {}, "仮", "線", "面が未確定", JOB, question=f"Q-{n}")
        for n in ("a", "b")
    ]
    packed = s6_stage._bundle_questions(records, [first, second, other_page, closed])
    assert len(packed) == 3
    bundle = next(q for q in packed if q.get("項目"))
    assert bundle["受ける形"] == {"項目": "それぞれの番号の入力欄"}
    assert [(q["番号"], q["候補"], q["差し替える記録"]) for q in bundle["項目"]] == [
        ("Q-a", ["柱甲"], ["a"]), ("Q-b", ["柱乙"], ["b"]),
    ]
    assert [r["問いの番号"] for r in records] == ["Q-a", "Q-b"]
    assert [r["まとめた問いの番号"] for r in records] == [bundle["番号"]] * 2


def test_6_accepts_a_dimension_from_the_paper_for_verified_faces():
    source = beam(written=None)
    left = column("左", (-40, -20, 10, 220))
    right = column("右", (990, -20, 1040, 220))

    def read(answers):
        return s6_stage._beam(source, [], [left, right], JOB, [section(190)], [], [], None, answers)

    pending, questions = read({})
    assert pending["状態"] == "仮"
    (q,) = questions
    assert q["入力の型"] == "I1"
    evidence = {"頁": 1, "bbox_紙pt": [5, 2, 8, 4]}
    wrong, _ = read({q["番号"]: {"長さ_mm": 900, "単位": "mm", "根拠": evidence}})
    assert wrong["状態"] == "仮"
    ready, closed = read({q["番号"]: {"長さ_mm": 980, "単位": "mm", "根拠": evidence}})
    assert ready["状態"] == "確定" and ready["出どころ"] == "人"
    assert ready["値"]["寸法の文字の根拠"] == evidence
    assert ready["問いの番号"] == q["番号"]
    assert closed[0]["状態"] == "閉じた"


@pytest.mark.parametrize("label", ["C1", "KC1"])
def test_5_uses_the_verified_column_outline_already_saved_by_symbols(label):
    from test_harness_v2_s4 import fixture, mark

    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"].update({
        "縮尺_mm_per_紙pt": 10,
        "通り芯_mm": {"X": {"X1": 0, "X2": 1000}, "Y": {"Y1": 500, "Y2": 1000}},
    })
    raw[1].words = [mark(label, 20, 50)]
    lists["断面"] = [{"番号": "柱断面", "状態": "確定", "値": {
        "符号": label, "部材の種類": "柱", "階": "基礎", "断面": {"幅_mm": 200, "せい_mm": 200},
    }}]
    proof = s5_stage.record(f"S4-plan-1階-word-1-{label}-face", "柱の輪郭の根拠",
                            {"bbox_mm": [100, 400, 300, 600]}, "確定", "線", "四辺の原線",
                            {"頁": "PLAN"}, refs=["柱断面"])
    result = s5_stage.run_stage(truth, roles, base, lists, {"records": [proof]}, raw)
    (support,) = result["支え"]
    assert support["値"]["種類"] == "柱"
    assert support["値"]["bbox_mm"] == [100, 400, 300, 600]
    assert proof["番号"] in support["頼った値"]
    assert support["状態"] == "仮"


def test_6_does_not_resolve_beam_waiting_for_earlier_foundation_members():
    source = beam(state="仮", question="Q-基礎の順")
    source["値"].update({"床の階": "基礎", "上流の梁の状態": "確定"})
    job = {**JOB, "床の階": "基礎"}
    left = column("左", (-40, -20, 10, 220))
    right = column("右", (990, -20, 1040, 220))
    row, questions = s6_stage._beam(source, [], [left, right], job, [section(190)], [], [], None, {})
    assert row["状態"] == "仮"
    assert row["値"]["長さ_mm"] is None
    assert row["問いの番号"] == "Q-基礎の順"
    assert not questions


def test_6_checks_the_existing_human_end_selection_before_asking_the_judge():
    source = beam()
    columns = [
        column("左1", (-50, -50, 10, 220)), column("左2", (-50, -50, 60, 220)),
        column("右", (990, -50, 1050, 220)),
    ]
    calls = []

    def judge(request):
        calls.append(request)
        return {"端": "2", "根拠": "面"}

    job = {**JOB, "紙面に戻す": lambda p: p}
    row, questions = s6_stage._beam(source, [], columns, job, [section(190)], [], [], judge,
                                    {"Q-梁1-S6-end-0": {"選んだ": "左1"}})
    assert calls == []
    assert row["状態"] == "確定" and row["出どころ"] == "人"
    assert row["問いの番号"] == questions[0]["番号"] and questions[0]["状態"] == "閉じた"
