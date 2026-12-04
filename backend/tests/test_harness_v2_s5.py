"""支えの段を、実案件と関係のない伏図と代役の応答で確かめる。"""

import math

import pytest
from test_harness_v2_s4 import fixture, line, mark

from src.services.harness_v2 import gates
from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_foundation as base
from src.services.harness_v2 import s5_geometry as geom
from src.services.harness_v2 import s5_stage as stage


def outline(x, y, u, v):
    points = [(x, y), (u, y), (u, v), (x, v)]
    return [line(*a, *b) for a, b in zip(points, points[1:] + points[:1])]


def test_input_uses_axis_direction_and_building_origin_at_each_intersection():
    basis = {
        "建物の座標": {
            "軸": {
                "X": {"図の向き": "y", "向き": -1, "ずらし_mm": 900},
                "Y": {"図の向き": "x", "向き": 1, "ずらし_mm": -300},
            }
        },
        "縮尺_mm_per_紙pt": 10,
        "通り芯_mm": {"X": {"X1": 500}, "Y": {"Y1": 100}},
    }
    (crossing,) = base.support_grid(basis)
    assert crossing == {
        "通り": {"X": "X1", "Y": "Y1"},
        "位置_mm": (500, 100),
        "位置_紙pt": (40, 40),
    }
    assert base.building_point(basis, 42, 37) == {"X_mm": 530, "Y_mm": 120}


def foundation_plan():
    truth, roles, ground, lists, raw = fixture()
    roles["pages"][0].update({"役目": "基礎伏図"})
    roles["pages"][0]["図"][0].update({"役目": "基礎伏図", "階": ["基礎"], "支える柱": []})
    scope = ground["図の土台"]["渡す図"]["plan"]
    scope.update({"階の対応": [{"床の階": "基礎", "支える柱": None}], "役目": "基礎伏図"})
    scope["縮尺_mm_per_紙pt"] = 10
    scope["通り芯_mm"] = {"X": {"X1": 200, "X2": 1000}, "Y": {"Y1": 500, "Y2": 1000}}
    scope["交点"] = base.support_grid(scope)
    raw[1].segments = outline(10, 39, 30, 61) + outline(90, 39, 110, 61)
    raw[1].words = [mark("F1", 20, 50), mark("F1", 100, 50)]
    lists["断面"] = [
        {
            "番号": "section",
            "状態": "確定",
            "値": {
                "符号": "F1",
                "部材の種類": "基礎",
                "階": None,
                "断面": {"幅_mm": 200, "せい_mm": 220},
            },
        },
        {
            "番号": "pile-section",
            "状態": "確定",
            "値": {
                "符号": "P1",
                "部材の種類": "基礎",
                "階": None,
                "断面": {"幅_mm": 200, "せい_mm": 220},
            },
        },
    ]
    beam = {
        "番号": "beam",
        "状態": "確定",
        "対象": "梁のスパン",
        "頼った値": ["beam-section"],
        "根拠の位置": {"頁": "S-TEST", "bbox_mm": [200, 450, 1000, 550]},
        "値": {
            "図": "plan",
            "棟": None,
            "床の階": "基礎",
            "符号": "FG1",
            "線の端_mm": [[(200, 450), (1000, 450)], [(200, 550), (1000, 550)]],
        },
    }
    source = {"gate": {"門": gates.PROVISIONAL}, "符号": [], "スパン": [beam]}
    return truth, roles, ground, lists, source, raw


def test_5_1_and_5_4_foundation_plan_reads_outlines_then_labels_and_clips_to_faces():
    result = stage.run_stage(*foundation_plan(), reviewer=lambda _: {"ありえない": []})
    assert result["gate"][stage.EXIT] == [1, 1]
    a, b = result["支え"]
    assert a["値"]["通り"] == {"X": "X1", "Y": "Y1"}
    assert a["値"]["断面_mm"] == [200, 220] and "section" in a["頼った値"]
    (joined,) = result["梁"]
    assert joined["値"]["内法の長さ_mm"] == 600
    assert joined["値"]["両端の支え"] == {"始端": a["番号"], "終端": b["番号"]}
    assert result["基礎の順番"] == ["杭頭", "独立基礎", "基礎の上の台", "基礎梁", "耐圧スラブ"]


def test_5_2_q8_validates_original_words_and_preserves_each_attempt():
    args = foundation_plan()
    args[-1][1].words = [mark("文字甲", 20, 50), mark("F1", 100, 50)]
    requests = []

    def judge(request):
        requests.append(request)
        return {
            "種類": "独立基礎",
            "近くの文字": "別の文字" if len(requests) == 1 else "文字甲",
            "根拠": "外周",
        }

    result = stage.run_stage(*args, judge=judge, reviewer=lambda _: {"ありえない": []})
    a, _ = result["支え"]
    assert [r["型"] for r in requests] == ["Q8", "Q8"]
    assert a["出どころ"] == "AI:Q8" and a["AI の答え"]["近くの文字"] == "文字甲"
    assert a["AI の試行"][0]["形"]
    assert a["AI の問い"]["状態"] == "閉じた"
    assert result["gate"][stage.EXIT] == [1, 1]
    assert result["gate"]["AI に聞いた回数"] == 3


def test_5_2_unconfirmed_type_is_question_and_holds_only_its_dependent_beam():
    args = foundation_plan()
    args[-1][1].words.pop(0)
    result = stage.run_stage(
        *args, judge=lambda _: {"種類": "不明", "近くの文字": "", "根拠": "札が見えない"}
    )
    a, b = result["支え"]
    assert a["値"]["種類"] is None and a["状態"] == "不明"
    assert b["状態"] == "確定" and result["gate"][stage.EXIT] == [0, 1]
    q = next(q for q in result["questions"] if q["番号"] == a["問いの番号"])
    assert q["入力の型"] == "I3" and set(q["候補"][:2]) == {"独立基礎", "杭"}
    resolved = stage.run_stage(*args, answers={q["番号"]: {"選んだ": "独立基礎"}})
    assert resolved["gate"][stage.EXIT] == [1, 1]
    assert resolved["流し直し"][0]["根拠の記録"] == a["番号"]
    assert b["番号"] not in resolved["流し直し"][0]["流し直す記録"]


def test_5_3_rotated_column_without_dimensions_is_provisional_and_mismatch_stays_open():
    angle = math.radians(30)
    points = [
        (
            100 + x * math.cos(angle) - y * math.sin(angle),
            110 + x * math.sin(angle) + y * math.cos(angle),
        )
        for x, y in ((-30, -10), (30, -10), (30, 10), (-30, 10))
    ]
    shape = geom.rectangle(points)
    crossing = {"通り": {"X": "X1", "Y": "Y1"}, "位置_mm": (70, 100)}
    value, state, _, _ = stage.column_position(shape, crossing, [])
    assert state == "仮" and value["片寄り_mm"] == pytest.approx([30, 10])
    assert value["向き_deg"] == pytest.approx(30)
    dims = [
        {"軸": "X", "端_mm": [(70, 115), (100, 115)], "寸法_mm": 30, "記録": "x"},
        {"軸": "Y", "端_mm": [(90, 100), (90, 110)], "寸法_mm": 10, "記録": "y"},
    ]
    _, state, _, refs = stage.column_position(shape, crossing, dims)
    assert state == "確定" and refs == ["x", "y"]
    dims[0]["寸法_mm"] = 60
    _, state, _, _ = stage.column_position(shape, crossing, dims)
    assert state == "不明"


def test_5_4_contact_uses_real_edges_and_wont_skip_an_unconfirmed_predecessor():
    ring = [(0, -30), (60, 0), (50, 20), (-10, -10)]
    shape = geom.rectangle(ring)
    beam = [[(25, 1), (120, 1)], [(25, 5), (120, 5)]]
    face = geom.end_face(beam, shape["外周_mm"], 0)
    assert face[0][0] != face[1][0]
    args = foundation_plan()
    args[-1][1].words.pop(0)
    result = stage.run_stage(*args)
    assert result["梁"][0]["状態"] == "仮"
    assert result["梁"][0]["値"]["内法の長さ_mm"] is None
    waiting_for = result["支え"][0]["問いの番号"]
    assert result["梁"][0]["問いの番号"] == waiting_for
    assert result["梁"][0]["値"]["先に確かめる問い"] == [waiting_for]
    assert any(q["番号"] == waiting_for and q["手"] == "5-2" for q in result["questions"])
    assert not any(q.get("手") == "5-4" for q in result["questions"])


def test_5_5_and_gate_keep_missing_beams_and_distinguish_bad_upstream():
    args = foundation_plan()
    first = stage.run_stage(*args)
    assert all(set(s0.RECORD_KEYS) <= r.keys() for r in first["records"])
    assert len({r["番号"] for r in first["records"]}) == len(first["records"])
    assert first["帳票の段別測定"][-1]["測定"][stage.EXIT] == [1, 1]
    args[4]["スパン"] = []
    args[4]["符号"] = [
        {
            "番号": "written",
            "状態": "仮",
            "頼った値": [],
            "根拠の位置": {"頁": "S-TEST"},
            "値": {"符号": "FG2", "種類": "大梁", "床の階": "基礎", "図": "plan"},
        }
    ]
    pending = stage.run_stage(*args)
    assert pending["gate"][stage.EXIT] == [0, 1] and pending["gate"]["門"] == gates.PROVISIONAL
    args[4]["gate"] = gates.outcome({"縮尺の確定値が矛盾": 1}, {})
    held = stage.run_stage(*args)
    assert held["gate"]["門"] == gates.STOP
    assert held["gate"]["管理の問い"]["入力の型"] == "I6"
    assert not held["支え"]


def test_5_1_reads_confirmed_fill_legend_before_nearby_label():
    args = foundation_plan()
    args[-1][1].words.pop(0)
    points = [(10, 39), (30, 39), (30, 61), (10, 61)]
    args[-1][1].fills = [((10, 39, 30, 61), "gray", points)]
    legend = {
        "番号": "fill-meaning",
        "状態": "確定",
        "値": {"色": "gray", "種類": "基礎の上の台", "図": "plan"},
    }
    result = stage.run_stage(*args, fill_meanings=[legend])
    a, b = result["支え"]
    assert a["値"]["種類"] == "基礎の上の台" and "fill-meaning" in a["頼った値"]
    assert b["値"]["種類"] == "独立基礎"


def test_5_5_keeps_a_conflicting_shelf_reading_and_manual_proof():
    args = foundation_plan()
    args[-1][1].words.pop(0)
    first = stage.run_stage(*args)
    support = first["支え"][0]
    saved = s0.shelf_record(
        "shelf",
        "先に読んだ支え",
        {"図": "plan", "通り": {"X": "X2", "Y": "Y1"}, "種類": "基礎の上の台"},
        "S0 0-3",
        "5-1",
        "後の読みと照合する",
        "別図の札",
        "p2",
        [1, 2, 3, 4],
        [],
    )
    checked = stage.run_stage(
        *args,
        shelves=[saved],
        answers={
            support["問いの番号"]: {"選んだ": "手拾いにする"},
            f"Q-{support['番号']}-manual": {
                "数量": 1,
                "単位": "本",
                "根拠": {"図番": "S-TEST", "計算式": "1"},
            },
        },
    )
    row = checked["支え"][0]
    assert row["状態"] == "手拾い" and checked["gate"]["手拾い"] == 1
    assert set(s0.HAND_PICK_PROOF) <= row["手拾いの証明"].keys()
    assert checked["棚"][0]["仮置き"]["最初の読み"]["種類"] == "基礎の上の台"
    assert checked["棚"][0]["仮置き"]["後の読み"][0]["種類"] == "独立基礎"
    assert any(
        q["番号"] == "Q-shelf-check-S5" and q["状態"] == "開いている" for q in checked["questions"]
    )


def test_5_gate_reviewer_has_numbers_only_and_unverified_claim_becomes_i6():
    args = foundation_plan()
    calls = []

    def reviewer(request):
        calls.append(request)
        return {"ありえない": [{"行": "beam", "数字": "1", "合わない相手": "縮尺", "理由": "確認"}]}

    result = stage.run_stage(*args, reviewer=reviewer)
    assert len(calls) == 1 and calls[0]["型"] == "Q12" and calls[0]["門の数"][stage.EXIT] == [1, 1]
    assert not ({"画像", "切り出し_紙pt", "図面"} & calls[0].keys())
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert any(q["入力の型"] == "I6" for q in result["questions"])


def test_5_gate_records_i6_when_reviewer_cannot_answer():
    result = stage.run_stage(
        *foundation_plan(), reviewer=lambda _: {"失敗": "審査の資料が足りない"}
    )
    [question] = [q for q in result["questions"] if q["入力の型"] == "I6"]
    assert question["状態"] == "開いている"
    review = next(row for row in result["records"] if row["番号"] == "S5-review")
    assert review["問いの番号"] == question["番号"]
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_s5_stop_checks_the_figures_saved_intersections_against_their_transform():
    args = foundation_plan()
    placement = args[2]["図の土台"]["渡す図"]["plan"]
    placement["交点"][0]["位置_紙pt"] = (220, 400)
    result = stage.run_stage(*args)
    assert result["gate"]["門"] == gates.STOP
    assert not result["支え"]


def test_5_4_uses_all_five_foundation_steps_in_order_and_holds_a_foundation_above_a_pending_pile():
    args = foundation_plan()

    def member(number, kind, state, outer):
        return stage.record(
            number,
            "基礎の平面形",
            {"種類": kind, "図": "plan", "床の階": "基礎", "外周_mm": outer},
            state,
            "線",
            "輪郭を読んだ",
            {"頁": "S-TEST"},
        )

    pile = member("pile", "杭", "仮", [(150, 440), (250, 440), (250, 560), (150, 560)])
    pedestal = member("pedestal", "基礎の上の台", "確定", [(150, 420), (270, 420), (270, 580), (150, 580)])
    slab = member("slab", "耐圧スラブ", "確定", [(310, 450), (890, 450), (890, 550), (310, 550)])
    result = stage.run_stage(*args, foundation_members=[slab, pedestal, pile])
    order = [r["値"]["順番"] for r in result["基礎"]]
    assert order == sorted(order) and set(order) == {1, 2, 3, 4, 5}
    first_base, second_base = [r for r in result["基礎"] if r["値"]["順番"] == 2]
    assert first_base["状態"] == "仮" and second_base["状態"] == "確定"
    assert "pile" in first_base["頼った値"]
    assert result["梁"][0]["状態"] == "仮"


def test_ai_crop_entry_retries_literal_mismatch_and_uses_png_only():
    from PIL import Image

    from src.services.harness_v2 import ai_roles

    class SavedAnswer:
        number = 0

        async def analyze_with_prompt(self, image, system, user, *, response_schema, **options):
            assert image.startswith(b"\x89PNG") and response_schema["required"] == [
                "種類",
                "近くの文字",
                "根拠",
            ]
            self.number += 1
            return {
                "success": True,
                "種類": "独立基礎",
                "近くの文字": "誤読" if self.number == 1 else "四角",
                "根拠": "輪郭",
            }

    ledger = ai_roles.AiLedger()
    def render(page):
        pytest.fail("Q8 は指定範囲だけを描く")

    render.region = lambda page, box, pixels: Image.new("RGB", (pixels, pixels))
    ask = ai_roles.make_crop_role(SavedAnswer(), ledger, render, {1: (80, 80)}, "Q8")
    result = ask(
        {
            "型": "Q8",
            "番号": "q",
            "頁": 1,
            "切り出し_紙pt": (0, 0, 70, 70),
            "対象_紙pt": (9, 10, 29, 30),
            "赤い枠の大きさ_mm": [200, 200],
            "寸法が合うリストの部材": [],
            "リストにある断面の寸法_mm": {},
            "周辺の文字": ["四角"],
            "問い": ai_roles.spec("Q8")["prompt"],
        }
    )
    assert result["送信回数"] == 2 and result["近くの文字"] == "四角"
    assert ledger.calls[0]["壊れた答え"]["近くの文字"] == "誤読"
