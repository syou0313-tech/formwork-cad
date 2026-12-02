"""高さの段を前段の保存形式から流す。図と読み役の答えは合成する。"""

import pytest
from PIL import Image

from src.services.harness_v2 import gates, s7_floors, s7_gate, s7_heights, s7_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
from src.services.harness_v2.s0_intake import make_record

TOP, BOTTOM, ABSOLUTE = s7_heights.TOP, s7_heights.BOTTOM, s7_heights.ABSOLUTE


def row(number, *, state="確定", refs=(), page="p2", **value):
    return make_record(number, number, value, state, "文字", ["D16"], "合成記録",
                       page=page, depends=refs)


def levels():
    entries = {name: {ABSOLUTE: height, "状態": "確定"}
               for name, height in (("1FL", 0), ("2FL", 3200))}
    return {
        "高さ": {"A": {"階": entries, "階高": {"1FL→2FL": 3200}, "GL": None,
                       "梁天端の既定": {"既定": "FL", "床からの高さ_mm": -50, "状態": "確定"}}},
        "records": [
            *[row(f"S2-height-A-{name}", **value) for name, value in entries.items()],
            row("S2-height-A-beam-top", 既定="FL", 床からの高さ_mm=-50),
        ],
    }


def beam(number="beam", **value):
    return row(number, **{"棟": "A", "符号": "G1", "床の階": "2階", "階識別子": "2FL",
                          "断面の記録": "sec", **value})


def section(depth=600, number="sec"):
    return row(number, 符号="G1", 部材="梁", 断面={"せい": depth})


def cut(number="cut", **value):
    return row(number, page="p6", 頁番号=6, 範囲_紙pt=[10, 10, 90, 90],
               対象_紙pt=[20, 20, 70, 40], **value)


def floor(number, *, top=None, finish=None, **value):
    return row(number, **{"棟": "A", "階識別子": "2FL", "厚さ_mm": 150,
                          **({ABSOLUTE: top, "高さの種類": "仕上げ" if finish is not None else "コンクリート天端"}
                             if top is not None else {}),
                          **({s7_floors.FINISH_THICKNESS: finish} if finish is not None else {}), **value})


def run(*, base=None, sections=None, beams=(), columns=(), support_beams=(), floors=(), records=(),
        shape=None, support=None, **kwargs):
    return s7_stage.run_stage(
        levels() if base is None else base, {"断面": [section()] if sections is None else sections},
        {"支え": list(columns), "梁": list(support_beams), **(support or {})},
        {"梁": list(beams), "床": list(floors), "records": list(records), **(shape or {})}, **kwargs,
    )


def measurements(result, kind):
    return result["測定"]["質問の条件"][kind]


def review_ok(_question):
    return {"ありえない": []}


def test_71_direct_mark_uses_saved_level_and_list_records():
    mark = row("mark", 天端="▽2FL-50", 下端="2FL-650")
    result = run(beams=[beam(高さ記号の記録="mark")], records=[mark], reviewer=review_ok)
    height, = result["梁の高さ"]
    assert (height["状態"], height["値"][TOP], height["値"][BOTTOM]) == ("確定", 3150, 2550)
    assert {"beam", "mark", "S2-height-A-2FL", "sec"} <= set(height["頼った値"])
    assert height["値"]["せいの出し方"] == "天端と下端の差"
    assert measurements(result, "Q10")["条件を評価した回数"] == 1
    assert measurements(result, "Q10")["呼んだ回数"] == 0
    assert result["gate"]["門"] == gates.GO


def test_71_matches_saved_list_by_symbol_when_beam_has_no_section_link():
    mark = row("mark", 天端="2FL", 下端="2FL-600")
    result = run(beams=[beam(断面の記録=None, 高さ記号の記録="mark")],
                 records=[mark], reviewer=review_ok)
    out, = result["梁の高さ"]
    assert (out["状態"], out["値"]["せい_mm"]) == ("確定", 600)
    assert "sec" in out["頼った値"]


def test_71_missing_datum_returns_to_s2_then_groups_inputs_by_page_and_reason():
    mark = row("mark", 天端="▽GL+300")
    beams = [beam("b1", 高さ記号の記録="mark"), beam("b2", 高さ記号の記録="mark"),
             {**beam("b3", 高さ記号の記録="mark"), "根拠の位置": {"頁": "p3"}}]
    base = levels()
    base["records"].append(row("S2-height-A-GL", state="不明", 道="⑦"))
    result = run(base=base, beams=beams, records=[mark], reviewer=review_ok)
    assert [r["値"]["戻す手"] for r in result["梁の高さ"]] == ["2-10b"] * 3
    group = next(q for q in result["questions"] if q.get("頁") == "p2")
    assert group["入力の型"] == "I1"
    assert {item["対象"] for item in group["項目"]} == {"b1", "b2"}
    assert {r for item in group["項目"] for r in item["差し替える記録"]} == {"b1-S7-ends", "b2-S7-ends"}
    assert result["測定"]["人への問い"] == 2
    assert result["gate"]["門"] == gates.PROVISIONAL


@pytest.mark.parametrize("reply, state", [
    ({"天端": "2FL-50", "下端": "2FL-650", "せい": 600, "根拠": "合成"}, "確定"),
    ({"天端": None, "下端": None, "せい": None, "根拠": "不明"}, "仮"),
])
def test_72_conditions_answer_and_default(reply, state):
    calls = []

    def reader(question):
        calls.append(question)
        return reply

    result = run(beams=[beam(高さ断面の記録="cut"), beam("no-cut")], records=[cut()],
                 reader=reader, reviewer=review_ok)
    assert [q.qid for q in calls] == ["Q10"]
    assert calls[0].crops[0].marks == ((20, 20, 70, 40),)
    height, without_crop = result["梁の高さ"]
    assert (height["状態"], height["値"][TOP], height["値"][BOTTOM]) == (state, 3150, 2550)
    assert height["AI の試行"][0]["採った"] == (state == "確定")
    assert height["AI の試行"][0]["指示文の版"]
    assert height["AI の試行"][0]["答え"] == reply
    assert without_crop["状態"] == "仮"
    assert "S2-height-A-beam-top" in without_crop["頼った値"]
    assert measurements(result, "Q10")["条件を評価した回数"] == 2
    assert measurements(result, "Q10")["呼んだ回数"] == 1


def test_72_shape_retry_and_wider_reread_route_disagreement_to_person():
    requests = []
    answers = iter([
        {},
        {"天端": "2FL", "下端": "2FL-500", "せい": 500, "根拠": "合成"},
        {"天端": "2FL", "下端": "2FL-600", "せい": 600, "根拠": "合成"},
    ])

    def reader(q):
        requests.append(q)
        return next(answers)

    result = run(beams=[beam(高さ断面の記録="cut")], records=[cut()], reader=reader, reviewer=review_ok)
    assert [q.qid for q in requests] == ["Q10", "Q10", "Q11"]
    assert requests[2].reread_crops[0].box_pt != requests[0].crops[0].box_pt
    height, = result["梁の高さ"]
    assert height["状態"] == "仮"
    assert height["AI の試行"][-1]["答え"]["せい"] == 600
    assert height["AI の試行"][-1]["検算"] == "元の答えと読み直しが食い違う"
    assert [trial["採った"] for trial in height["AI の試行"]] == [False, False, False]
    assert result["questions"][0]["入力の型"] == "I1"


def test_73_only_verified_upper_beam_ends_supply_column_depth():
    columns = [
        row(n, 棟="A", 種類="柱", 柱の階="1階", 床の階="2階", 階識別子="1FL")
        for n in ("c1", "c2", "c3")
    ]
    sources = [
        beam("b1", 両端の支え={"始端": "c1", "終端": "far"}),
        beam("b2", 両端の支え={"始端": "c2", "終端": "far"}),
        beam("b3", 両端の支え={"始端": "c2", "終端": "far"}, 断面の記録="deep"),
        beam("b4", 両端の支え={"始端": "c3", "終端": "far"}, 階識別子="1FL"),
        {**beam("b5", 両端の支え={"始端": "c3", "終端": "far"}), "状態": "仮"},
    ]
    result = run(columns=columns, support_beams=sources, sections=[section(), section(800, "deep")],
                 reviewer=review_ok)
    assert [(r["状態"], r["値"]["柱の高さ_mm"]) for r in result["柱の高さ"]] == [
        ("確定", 2600), ("仮", 2400), ("不明", None),
    ]
    first, second, third = result["柱の高さ"]
    assert {"b1", "sec"} <= set(first["頼った値"])
    assert {"b2", "b3", "deep"} <= set(second["頼った値"])
    assert "b4" not in third["頼った値"] and "b5" not in third["頼った値"]


def test_73_uses_later_confirmed_beam_section_for_the_same_upper_connection():
    column = row("c1", 棟="A", 種類="柱", 柱の階="1階", 床の階="2階", 階識別子="1FL")
    earlier = beam("same", 両端の支え={"始端": "c1", "終端": "far"})
    later = beam("same-S6", 両端の接続=["c1", "far"], 断面の記録="deep")
    result = run(columns=[column], support_beams=[earlier], beams=[later],
                 sections=[section(), section(800, "deep")], reviewer=review_ok)
    height, = result["柱の高さ"]
    assert (height["状態"], height["値"]["柱の高さ_mm"]) == ("確定", 2400)
    assert {"same-S6", "deep"} <= set(height["頼った値"])


def test_73_does_not_infer_upper_floor_across_a_gap_in_the_ledger():
    base = levels()
    book = base["高さ"]["A"]
    book["階"]["3FL"] = book["階"].pop("2FL")
    base["records"][1]["番号"] = "S2-height-A-3FL"
    column = row("c1", 棟="A", 種類="柱", 柱の階="1階", 階識別子="1FL")
    high = beam("third", 両端の支え={"始端": "c1", "終端": "far"}, 階識別子="3FL")
    result = run(base=base, columns=[column], support_beams=[high], reviewer=review_ok)
    height, = result["柱の高さ"]
    assert height["状態"] == "不明"
    assert height["値"]["柱の高さ_mm"] is None
    assert height["値"]["上の階識別子"] is None


def test_73_uses_list_depth_at_beam_end():
    column = row("c1", 棟="A", 種類="柱", 柱の階="1階", 床の階="2階", 階識別子="1FL")
    upper = beam("above", 両端の支え={"始端": "c1", "終端": "far"})
    listed = row("sec", 符号="G1", 端部={"せい": 800}, 中央={"せい": 600})
    result = run(columns=[column], support_beams=[upper], sections=[listed], reviewer=review_ok)
    height, = result["柱の高さ"]
    assert (height["状態"], height["値"]["柱の高さ_mm"]) == ("確定", 2400)

def test_74_reverse_edges_count_once_and_no_double_pick():
    left = floor("left", top=3200, 辺の記録=["shared"])
    right = floor("right", top=3170, finish=20, 辺の記録=["shared"])
    edge = row("shared", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]], 接する物="beam",
               両側の区画=["left", "right"])
    mark = row("mark", 天端="2FL", 下端="2FL-600")
    result = run(beams=[beam(高さ記号の記録="mark")], floors=[left, right],
                 records=[edge, mark], reviewer=review_ok)
    assert [r["値"][TOP] for r in result["床の高さ"]] == [3200, 3150]
    item, = result["床の辺"]
    assert item["値"]["段差_mm"] == 50
    assert item["値"][s7_floors.SIDE_HEIGHTS] == [150, 200]
    assert item["値"][s7_floors.RISER_AREA] is None
    assert result["gate"][s7_gate.EDGE] == [1, 1]


@pytest.mark.parametrize("step, area", [(19, None), (20, 12000)])
def test_74_pair_exact_existing_edges_and_configurable_threshold(step, area):
    a, b = floor("a", top=3200), floor("b", top=3200 - step)
    for zone, points in ((a, [[0, 0], [600, 0]]), (b, [[600, 0], [0, 0]])):
        zone["辺ごとの接する物"] = [{"辺": points, "接する物": "小口"}]
    result = run(floors=[a, b], reviewer=review_ok)
    edge, = result["床の辺"]
    assert edge["値"][s7_floors.RISER_AREA] == area
    assert {"a", "b"} <= set(edge["頼った値"])
    higher = run(floors=[a, b], step_min_mm=30, reviewer=review_ok)
    assert higher["床の辺"][0]["値"][s7_floors.RISER_AREA] is None


@pytest.mark.parametrize("answer, expected", [
    ({"天端": None, "下端": None, "せい": 70, "根拠": "断面"}, 70),
    ({"天端": None, "下端": None, "せい": None, "根拠": "不明"}, 40),
])
def test_74_step_mark_calls_q10_then_falls_back_to_finish(answer, expected):
    a, b = floor("a", 仕上げの厚さ_mm=50), floor("b", 仕上げの厚さ_mm=10)
    edge = row("step", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]], 接する物="小口",
               両側の区画=["a", "b"], 段差の記号あり=True, 高さ断面の記録="cut")
    result = run(floors=[a, b], records=[edge, cut()], shape={"床の辺": [edge]},
                 reader=lambda q: answer, reviewer=review_ok)
    out, = result["床の辺"]
    assert (out["状態"], out["値"]["段差_mm"]) == ("仮", expected)
    assert out["AI の試行"][0]["答え"] == answer
    assert out["問いの番号"]
    assert measurements(result, "Q10")["7-4"]["呼んだ回数"] == 1


def test_74_already_read_section_and_slope_do_not_use_finish_fallback():
    a, b = floor("a", 仕上げの厚さ_mm=50), floor("b", 仕上げの厚さ_mm=10)
    read = row("step-reading", 段差_mm=60)
    marked = row("step", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]], 接する物="小口",
                 両側の区画=["a", "b"], 段差の記号あり=True, 段差の記録="step-reading")
    sloped = {**a, "値": {**a["値"], "勾配": True}}
    result = run(floors=[a, b], records=[read], shape={"床の辺": [marked]}, reviewer=review_ok)
    assert result["床の辺"][0]["値"]["段差_mm"] == 60
    assert measurements(result, "Q10")["呼んだ回数"] == 0
    result = run(floors=[sloped, b], records=[read], shape={"床の辺": [marked]}, reviewer=review_ok)
    assert result["床の辺"][0]["値"]["扱い"] == "勾配"
    assert result["床の辺"][0]["値"]["段差_mm"] is None


def test_75_review_at_completed_divisions_and_gate_preserves_unproved_findings():
    calls = []

    def reviewer(q):
        calls.append(q)
        if q.step == "7-門":
            return {"ありえない": [{"行": "beam-S7-ends", "数字": "600",
                                  "合わない相手": "別の表", "理由": "合成指摘"}]}
        return {"ありえない": []}

    zone = floor("a", top=3200)
    zone["辺ごとの接する物"] = [{"辺": [[0, 0], [600, 0]], "接する物": "小口", "床の外縁": True}]
    result = run(beams=[beam(高さ記号の記録="mark")], records=[row("mark", 天端="2FL", 下端="2FL-600")],
                 floors=[zone], reviewer=reviewer)
    assert [q.step for q in calls] == ["7-5", "7-5", "7-門"]
    assert [{r["区分"] for r in q.shown["表"]} for q in calls] == [{"梁"}, {"梁", "床"}, {"梁", "床"}]
    assert not any(q.crops for q in calls)
    assert "門の数" in calls[-1].shown
    assert [q["入力の型"] for q in result["questions"]] == ["I6"]
    assert measurements(result, "Q12")["7-5"]["条件を評価した回数"] == 13
    assert measurements(result, "Q12")["7-門"]["条件を評価した回数"] == 1
    assert measurements(result, "Q12")["呼んだ回数"] == 3
    assert result["gate"]["門"] != gates.STOP
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]


def test_75_pending_lower_floor_does_not_hold_a_completed_upper_division():
    calls = []

    def reviewer(q):
        calls.append(q)
        return review_ok(q)

    result = run(beams=[beam("low", 階識別子="1FL", 床の階="1階"), beam("high", 高さ記号の記録="mark")],
                 records=[row("mark", 天端="2FL", 下端="2FL-600")], reviewer=reviewer)
    assert [q.step for q in calls] == ["7-5", "7-門"]
    assert {r["行"] for r in calls[0].shown["表"]} == {"high", "high-S7-ends"}
    assert {r["階"] for r in calls[0].shown["表"]} == {"2FL"}
    assert result["gate"][s7_gate.DEPTH] == [1, 2]


def test_gate_counts_bundled_review_question_once():
    def reviewer(q):
        return {"ありえない": [{"行": "beam-S7-ends", "数字": "600",
                              "合わない相手": "別の表", "理由": "合成指摘"}]}

    result = run(beams=[beam(高さ記号の記録="mark")], records=[row("mark", 天端="2FL", 下端="2FL-600")],
                 reviewer=reviewer, max_open=3)
    group, = result["questions"]
    assert len(group["項目"]) == 2
    assert result["測定"]["人への問い"] == result["gate"]["開いた問い"] == 1
    assert result["gate"]["門"] == gates.GO

def test_gate_stops_for_confirmed_review_discrepancy_and_names_upstream_step():
    def reviewer(q):
        facts = q.shown["検算"]
        items = [{"行": f["行"], "数字": f["数字"], "合わない相手": f["何"], "理由": "合成"}
                 for f in facts if f["何"] == "柱の面の間の長さ_mm"]
        return {"ありえない": items}

    source = beam(高さ記号の記録="mark", 長さ_mm=1200, 内法の長さ_mm=1000)
    result = run(beams=[source], records=[row("mark", 天端="2FL", 下端="2FL-600")], reviewer=reviewer)
    assert result["gate"]["門"] == gates.STOP
    assert result["gate"]["管理の問い"]["入力の型"] == "I6"
    assert result["戻す手"][0]["手"] == "6-1"


def test_gate_keeps_unclassified_support_and_missing_fields_visible():
    pending = row("support", state="仮", 種類=None)
    result = run(base={}, sections=[], beams=[beam()], columns=[pending], reviewer=review_ok)
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["gate"][s7_gate.DEPTH] == [0, 1]
    assert result["測定"]["高さが決まった部材"] == [0, 2]
    assert result["測定"]["不足した欄"]["S3 適用するリストのせい_mm"] == 1
    assert result["測定"]["不足した欄"]["S5 支えの種類"] == 1


def test_explicit_copies_of_edge_are_measured_once_and_confirmed_conflict_stops():
    a, b = floor("a", top=3200), floor("b", top=3150)
    left = row("edge-left", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]],
               両側の区画=["a", "b"], 接する物="小口")
    right = row("edge-right", 棟="A", 階識別子="2FL", 辺=[[600, 0], [0, 0]],
                両側の区画=["b", "a"], 接する物="小口")
    result = run(floors=[a, b], shape={"床の辺": [left, right]}, reviewer=review_ok)
    edge, = result["床の辺"]
    assert result["gate"][s7_gate.EDGE] == [1, 1]
    assert {"edge-left", "edge-right"} <= set(edge["頼った値"])
    right["値"]["接する物"] = "梁-別"
    result = run(floors=[a, b], shape={"床の辺": [left, right]}, reviewer=review_ok)
    assert result["gate"]["門"] == gates.STOP
    assert result["gate"][s7_gate.EDGE] == [0, 1]
    assert result["gate"]["原因の記録"] == ["edge-left"]


def test_port_uses_existing_numbered_receipts_with_mock_transport():
    with PipelineAI(MockAnswers(), lambda _: Image.new("RGB", (100, 100)), {6: (100, 100)}) as ai:
        ask = s7_stage.question_port(ai)
        result = run(beams=[beam(高さ断面の記録="cut")], records=[cut()], reader=ask, reviewer=ask)
        assert {x["指示文"]["型"] for x in ai.receipts.values()} == {"Q10", "Q12"}
        assert all(raw["原文"] for x in ai.receipts.values() for raw in x["試行"])
        assert result["梁の高さ"][0]["状態"] == "仮"


def test_audit_02_reconnects_a_changed_and_a_new_human_datum():
    from src.services.harness_v2 import s2_levels

    base = levels()
    book = base["高さ"]["A"]
    book["区画の FL"] = []
    ledger = {"棟": base["高さ"], "records": base["records"], "questions": [], "summary": {}}
    s2_levels.answer_floors(ledger, "A", {"2FL": 3300, "GL": -100})
    mark = row("updated", 天端="2FL", 下端="GL+2800")
    height, = run(base=base, beams=[beam(高さ記号の記録="updated")],
                  records=[mark])["梁の高さ"]
    assert (height["状態"], height["値"][TOP], height["値"][BOTTOM]) == ("確定", 3300, 2700)
    assert {"S2-height-A-2FL-answer", "S2-height-A-GL-answer"} <= set(height["頼った値"])


def test_audit_02_preserves_upstream_question_and_actual_route():
    base = levels()
    source = row("S2-height-A-GL", state="不明", 道="⑦")
    source["問いの番号"] = "Q-GL"
    base["records"].append(source)
    base["questions"] = [{"番号": "Q-GL", "状態": "開いている", "棟": "A"}]
    mark = row("no-gl", 天端="GL+3100", 下端="GL+2500")
    height, = run(base=base, beams=[beam(高さ記号の記録="no-gl")], records=[mark])["梁の高さ"]
    assert height["値"]["上流の問い"] == ["Q-GL"]
    assert height["値"]["試した道"] == [{"記録": "S2-height-A-GL", "道": "⑦"}]
    assert "S2-height-A-GL" in height["頼った値"]


def test_audit_03_applies_a_numbered_floor_answer_and_keeps_other_floors_out_of_replay():
    first = floor("finish", top=3200, 高さの種類="仕上げ")
    second = floor("other", top=3200)
    before = run(floors=[first, second])
    question = next(q for q in before["questions"] if q["対象"] == "finish")
    answer = {"対象": "finish", "単位": "mm", s7_floors.FINISH_THICKNESS: 40}
    result = run(floors=[first, second], answers={question["番号"]: answer})
    fixed, other = result["床の高さ"]
    assert (fixed["状態"], fixed["値"][TOP], fixed["値"][BOTTOM]) == ("確定", 3160, 3010)
    assert fixed["差し替え"]["前の値"][TOP] is None
    assert fixed["差し替え"]["問いの番号"] == question["番号"]
    assert fixed["差し替え"]["時刻"]
    assert {"finish", "S2-height-A-2FL"} <= set(fixed["頼った値"])
    assert next(q for q in result["questions"] if q["番号"] == question["番号"])["状態"] == "閉じた"
    division, = [r["番号"] for r in result["区分の進み"] if fixed["番号"] in r["頼った値"]]
    assert result["流し直し"] == [{"根拠の記録": fixed["番号"],
                               "流し直す記録": sorted([fixed["番号"], division]),
                               "続き": "7-3・7-4・接する部材の側面"}]
    assert other == before["床の高さ"][1]
    for bad in ({**answer, "単位": "m"}, {**answer, "対象": "other"},
                {**answer, s7_floors.FINISH_THICKNESS: -40}):
        rejected = run(floors=[first, second], answers={question["番号"]: bad})
        assert rejected["床の高さ"][0]["値"][TOP] is None
        assert next(q for q in rejected["questions"] if q["番号"] == question["番号"])["状態"] == "開いている"


def test_audit_04_a_single_mark_is_provisional_and_its_missing_end_goes_to_section():
    mark = row("one-end", 天端="2FL-50")
    member = beam(高さ記号の記録="one-end", 高さ断面の記録="cut")
    before, = run(beams=[member], records=[mark, cut()])["梁の高さ"]
    assert (before["状態"], before["確かめ"], before["値"][BOTTOM]) == ("仮", "未", 2550)
    calls = []

    def reader(question):
        calls.append(question)
        return {"天端": "2FL-50", "下端": "2FL-650", "せい": 600, "根拠": "合成"}

    height, = run(beams=[member], records=[mark, cut()], reader=reader)["梁の高さ"]
    assert [q.qid for q in calls] == ["Q10"]
    assert height["状態"] == "確定"


def test_audit_05_keeps_building_position_and_paper_mark_and_basis_source():
    member = beam(高さ断面の記録="cut")
    member["根拠の位置"]["bbox_mm"] = [200, 400, 800, 500]
    detail = cut(高さの基準="2FL")
    mark = row("relative", 天端="-50", 下端="-650")
    from_mark, = run(beams=[{**member, "値": {**member["値"], "高さ記号の記録": "relative"}}],
                     records=[mark, detail])["梁の高さ"]
    assert from_mark["状態"] == "確定"
    assert "cut" in from_mark["頼った値"]
    from_section, = run(beams=[member], records=[detail], reader=lambda q: {
        "天端": "-50", "下端": "-650", "せい": 600, "根拠": "合成",
    })["梁の高さ"]
    location = from_section["根拠の位置"]
    assert location["bbox_mm"] == [200, 400, 800, 500]
    assert list(location["紙の上の位置"]["bbox_pt"]) == [20, 20, 70, 40]
    assert "cut" in from_section["頼った値"]


@pytest.mark.parametrize("lower, upper, named, expected", [
    ("3FL", "RFL", False, 2400), ("1FL", "3FL", True, None),
])
def test_audit_06_checks_the_same_adjacency_for_explicit_and_inferred_upper_floor(lower, upper, named, expected):
    base = levels()
    base["高さ"]["A"]["階"] = {lower: {ABSOLUTE: 0}, upper: {ABSOLUTE: 3000}}
    base["records"] = [row(f"S2-height-A-{name}", **entry) for name, entry in base["高さ"]["A"]["階"].items()]
    col = row("column", 棟="A", 種類="柱", 柱の階=lower, **({"床の階": upper} if named else {}))
    above = beam("above", 階識別子=upper, 両端の支え={"始端": "column", "終端": "far"})
    height, = run(base=base, columns=[col], support_beams=[above])["柱の高さ"]
    assert height["値"]["柱の高さ_mm"] == expected


def test_audit_09_conflicting_zero_gap_reads_section_and_finish_only_stays_provisional():
    a, b = floor("a", top=3000), floor("b", top=3000)
    edge = row("marked", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]], 接する物="小口",
               両側の区画=["a", "b"], 段差の記号あり=True, 高さ断面の記録="cut")
    calls = []

    def reader(question):
        calls.append(question)
        return {"天端": None, "下端": None, "せい": 50, "根拠": "断面"}

    out, = run(floors=[a, b], shape={"床の辺": [edge]}, records=[cut()], reader=reader)["床の辺"]
    assert len(calls) == 1
    assert (out["状態"], out["値"]["段差_mm"]) == ("仮", 50)
    a, b = floor("a", top=3200, 高さの種類="仕上げ"), floor("b", top=3150, 高さの種類="仕上げ")
    out, = run(floors=[a, b], shape={"床の辺": [edge]})["床の辺"]
    assert (out["状態"], out["値"]["段差_mm"], out["出どころ"]) == ("仮", 50, "仕上げの高さの差")


def test_audit_10_merges_reverse_edge_evidence_and_records_conflicting_heights():
    a, b = floor("a", top=3000, 勾配=True), floor("b", top=3000)
    common = {"棟": "A", "階識別子": "2FL", "接する物": "小口"}
    left = row("left-edge", **common, 辺=[[0, 0], [600, 0]], 両側の区画=["a", "b"],
               両側の辺の天端_1階基準_mm=[3000, 3000])
    right = row("right-edge", **common, 辺=[[600, 0], [0, 0]], 両側の区画=["b", "a"],
                段差の記号あり=True, 高さ断面の記録="cut", 両側の辺の天端_1階基準_mm=[3000, 3001])
    result = run(floors=[a, b], shape={"床の辺": [left, right]}, records=[cut()])
    out, = result["床の辺"]
    assert out["状態"] != "確定"
    assert out["値"]["段差の記号あり"] is True
    assert out["値"]["高さ断面の記録"] == "cut"
    assert out["値"]["辺の食い違い"]["両側の辺の天端_1階基準_mm"] == {"a": [3000, 3001]}
    assert {"left-edge", "right-edge"} <= set(out["頼った値"])


def test_audit_13_confirmed_floor_without_shared_edge_inventory_holds_the_gate():
    source = beam(高さ記号の記録="mark")
    mark = row("mark", 天端="2FL", 下端="2FL-600")
    zone = floor("unmapped", top=3200)
    result = run(beams=[source], floors=[zone], records=[mark], reviewer=review_ok)
    assert result["gate"][s7_gate.DEPTH] == [1, 1]
    assert result["gate"]["共有辺を数えられない区画"] == ["unmapped"]
    assert dict(result["gate"]["後で詰める"])["床区画の共有辺を数えられない"] == 1
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_audit_01_connects_height_evidence_by_a_unique_source_member():
    marked = beam("direct", 元の部材="placed-direct")
    fallback = beam("fallback", 元の部材="placed-fallback")
    evidence = row("located-mark", 棟="A", 階識別子="2FL", 部材="placed-direct",
                   天端="2FL", 下端="2FL-600")
    drawing = cut("located-cut", 棟="A", 階識別子="2FL", 部材="placed-fallback")
    calls = []

    def reader(question):
        calls.append(question)
        return {"天端": "2FL", "下端": "2FL-600", "せい": 600, "根拠": "合成"}

    result = run(beams=[marked, fallback], shape={"高さの記号": [evidence], "高さの断面": [drawing]}, reader=reader)
    assert [v["状態"] for v in result["梁の高さ"]] == ["確定", "確定"]
    first, second = result["梁の高さ"]
    assert "located-mark" in first["頼った値"] and "located-cut" in second["頼った値"]
    assert [q.number for q in calls] == ["Q10-fallback-7-2"]


def test_audit_07_retains_position_matched_floor_candidate_and_later_reading():
    base = levels()
    zone = floor("region", 図="figure")
    zone["根拠の位置"]["紙の上の位置"] = {"bbox_pt": [0, 0, 50, 50]}
    candidate = {ABSOLUTE: 3150, "階識別子": "2FL", "図": ["figure"], "頁": "p2",
                 "範囲_紙pt": [10, 10, 20, 20], "記録番号": "split"}
    base["高さ"]["A"]["区画の FL"] = [candidate]
    base["records"].append(row("split", state="仮", **candidate))
    shelf = row("shelf", state="仮", 棟="A")
    shelf["根拠の位置"]["紙の上の位置"] = {"bbox_pt": [10, 10, 20, 20]}
    shelf["仮置き"] = {"最初の読み": {"図": "figure", "階識別子": "2FL", "原文": "床段差"}, "戻す手": "7-4"}
    result = run(base=base, floors=[zone], shape={"棚": [shelf]})
    height, = result["床の高さ"]
    assert height["値"][TOP] is None
    assert height["値"]["高さの候補"] == ["split", "shelf"]
    zone["値"].update({ABSOLUTE: 3150, "高さの種類": "コンクリート天端"})
    result = run(base=base, floors=[zone], shape={"棚": [shelf]})
    height, = result["床の高さ"]
    assert height["値"][TOP] == 3150
    assert {"split", "shelf", "region"} <= set(height["頼った値"])
    assert result["棚"][0]["仮置き"]["後の読み"]["記録番号"] == "region"


def test_audit_08_passes_two_positions_and_rejects_unclassified_end_heights():
    a, b = floor("a"), floor("b")
    edge = row("step", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]], 接する物="小口",
               両側の区画=["a", "b"], 段差の記号あり=True, 高さ断面の記録="cut")
    detail = cut(**{"両側の対象_紙pt": {"a": [20, 20, 40, 40], "b": [50, 42, 70, 62]}})
    calls = []

    def reader(question):
        calls.append(question)
        return {"天端": "2FL", "下端": "2FL-50", "せい": 50, "根拠": "仕上げの高さ"}

    result = run(floors=[a, b], shape={"床の辺": [edge]}, records=[detail], reader=reader)
    assert calls[0].crops[0].marks == ((20, 20, 40, 40), (50, 42, 70, 62))
    assert calls[0].shown["高さの種類"] == "コンクリート天端"
    assert result["床の辺"][0]["値"]["段差_mm"] is None


def test_audit_11_waits_for_stage_scope_and_accumulates_symbol_opening_and_door():
    scope = {"棟": "A", "階識別子": "2FL", "区分": "梁"}
    symbol = row("symbol", 棟="A", 階識別子="2FL", 種類="大梁")
    scopes = {"区分の進み": [{**scope, "状態": "仮"}], "符号": [symbol]}
    calls = []
    source = beam(高さ記号の記録="mark")
    mark = row("mark", 天端="2FL", 下端="2FL-600")
    floor_zone = floor("floor", top=3000)
    floor_zone["辺ごとの接する物"] = [{"床の外縁": True, "辺": [[0, 0], [100, 0]]}]
    wall = row("wall", 棟="A", 階識別子="2FL")
    door = row("door", 開口の数=1)
    shape = {"壁": [wall], "建具": [door], "開口": [
        row("opening", 床="floor", 控除_mm2=30), row("wall-opening", refs=["door"], 壁="wall", 面積_mm2=500),
    ]}

    def reviewer(question):
        calls.append(question)
        return review_ok(question)

    pending = run(beams=[source], floors=[floor_zone], records=[mark], shape=shape,
                  symbol_result=scopes, reviewer=reviewer)
    assert not any(r["行"] == "beam-S7-ends" for q in calls for r in q.shown["表"])
    assert pending["gate"]["門"] == gates.PROVISIONAL
    assert dict(pending["gate"]["後で詰める"])["前の段が確認待ちの区分"] == 1
    calls.clear()
    scopes["区分の進み"][0]["状態"] = "済"
    run(beams=[source], floors=[floor_zone], records=[mark], shape=shape, symbol_result=scopes, reviewer=reviewer)
    assert {"symbol", "opening", "wall-opening", "door"} <= {r["行"] for r in calls[-1].shown["表"]}


def test_audit_12_routes_from_evidence_and_remeasures_a_corrected_upstream():
    foundation = {**row("foundation"), "段": "S2", "手": "2-1"}
    evidence = {**row("measured-geometry", refs=["foundation"]), "段": "S5", "手": "5-4"}
    source = {**beam(高さ記号の記録="mark", 長さ_mm=1200, 内法の長さ_mm=1000),
              "段": "S6", "手": "6-1", "頼った値": ["measured-geometry"]}
    mark = row("mark", 天端="2FL", 下端="2FL-600")

    def reviewer(question):
        return {"ありえない": [{"行": f["行"], "数字": f["数字"], "合わない相手": f["何"], "理由": "合成"}
                              for f in question.shown["検算"]]}

    before = run(beams=[source], records=[mark, evidence, foundation], reviewer=reviewer)
    route, = before["戻す手"]
    assert {"beam", "measured-geometry"} <= set(route["照らす記録"])
    calls = []

    def remeasure(stage, targets):
        calls.append((stage, targets))
        fixed = {**source, "値": {**source["値"], "長さ_mm": 1000}}
        return run(beams=[fixed], records=[mark, evidence], reviewer=reviewer)

    q = before["gate"]["管理の問い"]
    after = run(beams=[source], records=[mark, evidence, foundation], reviewer=reviewer,
                previous_gate=before["gate"], answers={q["番号"]: {"選んだ": "直す", "理由": "照合した"}},
                remeasure=remeasure)
    assert calls == [("S5", ("beam",))]
    assert after["gate"]["門"] == gates.GO
    assert after["questions"][-1]["状態"] == "閉じた"
    incomplete = run(beams=[source], records=[mark, evidence, foundation], reviewer=reviewer,
                     previous_gate=before["gate"], answers={q["番号"]: {"選んだ": "直す", "理由": "照合した"}},
                     remeasure=lambda *_: run(beams=[], reviewer=reviewer))
    assert incomplete["gate"]["門"] == gates.STOP
    assert incomplete["questions"][-1]["状態"] == "直す待ち"


def test_conflicting_section_offers_a_correction_for_confirmed_floor():
    a, b = floor("a", top=3000), floor("b", top=3000)
    section = row("read-step", 段差_mm=60)
    edge = row("step", 棟="A", 階識別子="2FL", 辺=[[0, 0], [600, 0]], 接する物="小口",
               両側の区画=["a", "b"], 段差の記号あり=True, 段差の記録=section["番号"])
    args = {"floors": [a, b], "records": [section], "shape": {"床の辺": [edge]}}
    first = run(**args)
    inquiry = next(q for q in first["questions"] if q["手"] == "7-4")
    edit = next(item for item in inquiry["見直す区画"] if item["区画"] == "a")
    assert edit["問いの番号"]
    revised = run(**args, answers={edit["問いの番号"]: {"対象": "a", "単位": "mm",
                                                          s7_floors.TOP: 3060}})
    fixed = next(r for r in revised["床の高さ"] if r["値"]["区画"] == "a")
    assert fixed["差し替え"]
    assert revised["床の辺"][0]["値"]["段差_mm"] == 60


def test_unconfirmed_foundation_side_is_in_division_review_inventory():
    foundation = row("f", 種類="基礎", 棟="A", 床の階="基礎")
    foundation.update({"段": "S5", "手": "5-2", "対象": "支え"})
    side = row("f-side", 種類="地盤面", 部材="f", 棟="A", 床の階="基礎")
    side.update({"段": "S6", "手": "6-9b", "対象": "地盤に接する面", "状態": "仮", "頼った値": ["f"]})
    result = run(support={"支え": [foundation]}, shape={"records": [side]})
    division = next(r for r in result["records"] if r["対象"] == "区分の進み" and r["値"]["区分"] == "基礎")
    assert division["値"]["段別"]["S6"] == {"状態": "確認待ち", "根拠": ["f-side"]}


def test_foundation_inventory_requires_a_ground_face_handoff_for_each_foundation():
    first, second = [row(number, 種類="基礎", 棟="A", 床の階="基礎") for number in ("f1", "f2")]
    for foundation in (first, second):
        foundation.update({"段": "S5", "手": "5-2", "対象": "支え"})
    side = row("f-side", 種類="地盤面", 部材="f1", 棟="A", 床の階="基礎")
    side.update({"段": "S6", "手": "6-9b", "対象": "地盤に接する面", "頼った値": ["f1"]})
    result = run(support={"支え": [first, second]}, shape={"records": [side]})
    division = next(r for r in result["records"] if r["対象"] == "区分の進み" and r["値"]["区分"] == "基礎")
    assert division["値"]["段別"]["S6"]["状態"] == "確認待ち"
    assert division["値"]["段別"]["S6"]["面の記録が不足した部材"] == ["f2"]
