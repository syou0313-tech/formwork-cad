"""最下階の柱の下端と基礎柱の区間の決め方（純な関数・DB を使わない・2026-11-14）。

期待値は製品のコードを使わない手計算（非公開の置き場 experiments/2026-11-14-drafts/lowest-column/
lowest_column_handcalc.py → expected-11.json・壁打ちが 16:5x までに 46 行を検算）の数を、ここに数で書いたもの。
手計算の部品は読み込まない。型枠と体積の値（17.60㎡ など）は形の計算の試験（test_lowest_column_geometry.py）で見る。
柱 C1 は 1.0×1.0・芯 0,0・今の箱 z 0〜4.0・階 1F。基礎梁は幅 0.5・成 1.5・長さ 3.0 で柱の 4 面で終わる（形ごとに変える）。
"""
from __future__ import annotations

import pytest

from src.services.lowest_column import (
    CHOICE_FAR,
    CHOICE_FLOOR,
    CHOICE_LOWEST,
    CHOICE_NO_FOUNDATION_COLUMN,
    CHOICE_SHORTEN,
    LOWEST_COLUMN_BEAM_TOP,
    LOWEST_COLUMN_FLOOR,
    LOWEST_COLUMN_STANDARD,
    PlacementMember,
    decide_columns,
    resolve_lowest_column_setting,
)

FLOORS = {"B1": -4.0, "1F": 0.0, "2F": 4.0, "3F": 8.0, "PH": 16.0}


def box(kind, name, x0, x1, y0, y1, z0, z1, floor="1F", **extra):
    return PlacementMember(id=name, type=kind, name=name, floor_name=floor, floor_elevation=FLOORS[floor],
                           x0=x0, x1=x1, y0=y0, y1=y1, z0=z0, z1=z1, **extra)


def column(name="C1", x=0.0, y=0.0, size=1.0, z0=0.0, z1=4.0, floor="1F"):
    h = size / 2
    return box("COL", name, x - h, x + h, y - h, y + h, z0, z1, floor)


def ring(top, width=0.5, depth=1.5, length=3.0, tops=None, cx=0.0, prefix="FG", half=0.5):
    """柱（2×half 角・芯 cx,0）の 4 面で終わる基礎梁"""
    tops = tops or {}
    spans = {"E": (half, half + length, -width / 2, width / 2), "W": (-half - length, -half, -width / 2, width / 2),
             "N": (-width / 2, width / 2, half, half + length), "S": (-width / 2, width / 2, -half - length, -half)}
    return [box("FGB", f"{prefix}-{k}", x0 + cx, x1 + cx, y0, y1, tops.get(k, top) - depth, tops.get(k, top))
            for k, (x0, x1, y0, y1) in spans.items()]


def footing(top, size=2.0, height=0.8, name="F1"):
    return box("FND", name, -size / 2, size / 2, -size / 2, size / 2, top - height, top)


def decide(members, setting=LOWEST_COLUMN_BEAM_TOP, choices=None):
    return decide_columns(members, setting, choices)


# ---- 最下階の柱（1〜13・境界）: 案件の設定「基礎柱は数えない」で、置かれ方の決め方だけを見る ----

def test_1_four_beams_same_top_extend_to_beam_top():
    d = decide([column()] + ring(-0.4))["C1"]
    assert (d.kind, d.state, d.bottom, d.question, d.foundation_column) == ("lowest", "extend", -0.4, None, None)
    assert d.extension == pytest.approx(0.4)


def test_2a_mixed_tops_default_highest_and_asks():
    members = [column()] + ring(-0.4, tops={"E": -0.65})
    d = decide(members)["C1"]
    assert (d.state, d.bottom) == ("mixed", -0.4)
    assert d.question["kind"] == "mixed_tops" and d.question["tops"] == [-0.65, -0.4]
    assert (d.question["area_m2"], d.question["volume_m3"]) == (1.6, 0.4)
    low = decide(members, choices={"C1": CHOICE_LOWEST})["C1"]
    assert (low.state, low.bottom) == ("mixed", -0.65)
    floor = decide(members, choices={"C1": CHOICE_FLOOR})["C1"]
    assert (floor.state, floor.bottom, floor.question) == ("floor", 0.0, None)


def test_2b_same_width_beams_do_not_change_the_decision():
    d = decide([column()] + ring(-0.4, width=1.0, tops={"E": -0.65}))["C1"]
    assert (d.state, d.bottom) == ("mixed", -0.4)


def test_3_beam_top_above_column_bottom_is_not_shortened_and_asks():
    members = [column()] + ring(0.2)
    d = decide(members)["C1"]
    assert (d.state, d.bottom, d.question["kind"]) == ("above", 0.0, "foundation_above")
    short = decide(members, choices={"C1": CHOICE_SHORTEN})["C1"]
    assert (short.state, short.bottom, short.question) == ("short", 0.2, None)


def test_4_footing_only_extend_to_footing_top():
    d = decide([column(), footing(-0.6)])["C1"]
    assert (d.state, d.bottom, d.question) == ("extend", -0.6, None)
    assert "独立基礎の上面" in d.reason


def test_5_column_with_nothing_below_asks_with_same_floor_range():
    d = decide([column("C1"), column("C2", x=10.0)] + ring(-0.4))
    assert (d["C1"].state, d["C1"].bottom) == ("extend", -0.4)
    c2 = d["C2"]
    assert (c2.kind, c2.state, c2.bottom) == ("nothing", "none", 0.0)
    assert (c2.question["area_low_m2"], c2.question["area_high_m2"]) == (1.6, 1.6)
    assert (c2.question["volume_low_m3"], c2.question["volume_high_m3"]) == (0.4, 0.4)


def test_6_penthouse_column_on_roof_slab_only_is_asked_not_extended():
    """上の階で床板だけの上に立つ柱は延ばさずに聞く（量の分からない疑い）。床板はどの階でも柱の足元に重なるので、
    聞かないと「下の柱の読み落とし」「間の階で外した基礎」を黙って通す（2026-11-14 壁打ち。前は聞かなかった）"""
    roof = box("SLB", "S-R", 18.0, 22.0, -2.0, 2.0, 15.85, 16.0, floor="PH")
    d = decide([column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")] + ring(-0.4) + [roof])
    assert (d["CP"].kind, d["CP"].state, d["CP"].bottom) == ("on_upper_slab", "none", 16.0)
    assert d["CP"].question["kind"] == "peers" and "量の分からない疑い" in d["CP"].question["note"]
    assert d["C1"].bottom == -0.4


def test_6b_penthouse_column_with_nothing_below_asks_unknown_amount():
    d = decide([column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")] + ring(-0.4))["CP"]
    assert (d.kind, d.bottom) == ("nothing", 16.0)
    assert d.question["kind"] == "peers" and "量の分からない疑い" in d.question["note"]


def test_7_project_setting_floor_keeps_floor_bottom():
    d = decide([column()] + ring(-0.4), setting=LOWEST_COLUMN_FLOOR)["C1"]
    assert (d.state, d.bottom, d.question, d.foundation_column) == ("floor", 0.0, None, None)


def test_8_slabs_touching_four_sides_do_not_change_the_decision():
    slabs = [box("SLB", "S-E", 0.5, 4.0, -0.5, 0.5, -0.15, 0.0), box("SLB", "S-W", -4.0, -0.5, -0.5, 0.5, -0.15, 0.0),
             box("SLB", "S-N", -4.0, 4.0, 0.5, 4.0, -0.15, 0.0), box("SLB", "S-S", -4.0, 4.0, -4.0, -0.5, -0.15, 0.0)]
    assert decide([column()] + ring(-0.4) + slabs)["C1"].bottom == -0.4


def test_8b_slabs_to_column_center_foundation_comes_before_standing_on_slab():
    quads = [box("SLB", "S-NE", 0.0, 4.0, 0.0, 4.0, -0.15, 0.0), box("SLB", "S-NW", -4.0, 0.0, 0.0, 4.0, -0.15, 0.0),
             box("SLB", "S-SW", -4.0, 0.0, -4.0, 0.0, -0.15, 0.0), box("SLB", "S-SE", 0.0, 4.0, -4.0, 0.0, -0.15, 0.0)]
    d = decide([column()] + ring(-0.4) + quads)["C1"]
    assert (d.kind, d.state, d.bottom) == ("lowest", "extend", -0.4)


def test_9_stepped_foundation_both_sides_extend_without_a_height_number():
    d = decide([column("C1"), column("C3", x=10.0, z0=-0.6)] + ring(-0.4) + ring(-1.0, cx=10.0, prefix="FG3"))
    assert (d["C1"].bottom, d["C3"].bottom) == (-0.4, -1.0)


def test_10a_lowest_floor_column_on_girder_only_asks_if_it_is_a_foundation_beam():
    d = decide([column(), box("GIR", "G1", -4.0, 4.0, -0.25, 0.25, -0.7, 0.0)])["C1"]
    assert (d.kind, d.state, d.bottom) == ("beam_lowest", "beam_below", 0.0)
    assert d.question["kind"] == "beam_below" and d.question["beams"] == ["G1"]
    assert (d.question["area_m2"], d.question["volume_m3"]) == (0.0, 0.0)


def test_10b_lowest_floor_girder_below_with_gap_asks_with_extension_amount():
    d = decide([column(), box("GIR", "G1", -4.0, 4.0, -0.25, 0.25, -1.1, -0.4)])["C1"]
    assert (d.kind, d.bottom) == ("beam_lowest", 0.0)   # 梁の上と梁が下に離れてあるは 1 つの決め方（2026-11-14 壁打ち）
    assert (d.question["area_m2"], d.question["volume_m3"], d.question["side"]) == (1.6, 0.4, "shortfall")


# ---- 足元の部材（2026-11-14 壁打ち 20:4x・数でなく階で決める。延ばす・延ばさないは変えない・手計算 14a〜14d）----

def test_14a_upper_column_on_receiving_beam_at_fl_minus_10_is_not_asked():
    """上の階の柱の足元の梁の天端が 2FL-10（凡例の白）でも受け梁で、聞かない。接する幅 2.25mm の数で決めると
    「何も接しない」になり、受け梁の上の柱（塔屋・セットバック）まで聞いていた"""
    c2 = column("C2", x=20.0, size=0.6, z0=4.0, z1=8.0, floor="2F")
    g2 = box("GIR", "G2", 18.0, 22.0, -0.3, 0.3, 3.29, 3.99, floor="2F")
    d = decide([column(), c2] + ring(-0.4) + [g2])["C2"]
    assert (d.kind, d.state, d.bottom, d.question) == ("on_upper", "not_lowest", 4.0, None)


def test_14b_upper_column_on_slab_only_at_fl_minus_10_is_asked():
    """天端 2FL-10 の床板だけの上の上の階の柱は、床板だけの上として聞く（下の柱の読み落とし・基礎の入力漏れの恐れ）"""
    c2 = column("C2", x=20.0, size=0.6, z0=4.0, z1=8.0, floor="2F")
    s2 = box("SLB", "S2", 18.0, 22.0, -2.0, 2.0, 3.84, 3.99, floor="2F")
    d = decide([column(), c2] + ring(-0.4) + [s2])["C2"]
    assert (d.kind, d.state, d.bottom) == ("on_upper_slab", "none", 4.0)
    assert d.question["kind"] == "peers" and "量の分からない疑い" in d.question["note"]


def test_14c_beam_one_story_below_is_not_a_receiving_beam():
    """1 階分下の梁（天端が下の柱のある階の高さ）は足元にしない。受け梁と取り違えると、下の柱の読み落としを黙って通す"""
    c2 = column("C2", x=10.0, size=0.6, z0=4.0, z1=8.0, floor="2F")
    c3 = column("C3", x=20.0, size=0.6, z0=8.0, z1=12.0, floor="3F")
    g2 = box("GIR", "G2", 18.0, 22.0, -0.3, 0.3, 3.3, 4.0, floor="2F")
    d = decide([column(), c2, c3] + ring(-0.4) + [g2])["C3"]
    assert (d.kind, d.state, d.bottom) == ("nothing", "none", 8.0)
    assert d.question["kind"] == "peers"


def test_14d_lowest_floor_asks_about_the_beam_below_the_slab_first():
    """一番低い階で柱の下が床板で、その下に梁がある → 梁を先に聞く（基礎梁と答えると延びる量つき・梁の上と梁が下に離れて
    あるを 1 つの決め方にした）。前は床板だけの上として量の分からない問いになっていた"""
    s1 = box("SLB", "S1", -4.0, 4.0, -4.0, 4.0, -0.15, 0.0)
    g1 = box("GIR", "G1", -4.0, 4.0, -0.25, 0.25, -1.1, -0.4)
    d = decide([column(), s1, g1])["C1"]
    assert (d.kind, d.state, d.bottom) == ("beam_lowest", "beam_below", 0.0)
    assert d.question["beams"] == ["G1"]
    assert (d.question["area_m2"], d.question["volume_m3"], d.question["side"]) == (1.6, 0.4, "shortfall")


def test_10c_penthouse_column_on_roof_girder_is_not_asked():
    girder = box("GIR", "RG1", 18.0, 22.0, -0.3, 0.3, 15.3, 16.0, floor="PH")
    d = decide([column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")] + ring(-0.4) + [girder])
    assert (d["CP"].kind, d["CP"].question) == ("on_upper", None)


BASE = dict(bottom_face_policy="base")


def test_11a_answered_base_slab_only_extend_to_slab_top():
    d = decide([column(), box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, **BASE)])["C1"]
    assert (d.state, d.bottom) == ("extend", -0.6)
    assert "答えた底盤の天端" in d.reason


def test_11b_unanswered_base_candidate_asks_without_extending():
    d = decide([column(), box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, is_base_candidate=True)])["C1"]
    assert (d.kind, d.bottom) == ("candidate", 0.0)
    q = d.question
    assert (q["kind"], q["side"], q["slabs"], q["area_m2"], q["volume_m3"]) == ("base_candidate", "shortfall", ["FS1"], 2.4, 0.6)


def test_11c_foundation_beam_comes_before_answered_base_slab():
    d = decide([column()] + ring(-0.4) + [box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, **BASE)])["C1"]
    assert d.bottom == -0.4


@pytest.mark.parametrize("extra", [dict(is_base_candidate=True), BASE], ids=["11d_unanswered", "11e_answered"])
def test_11d_11e_footing_comes_before_slab_answer(extra):
    doma = box("SLB", "S-D", -4.0, 4.0, -4.0, 4.0, -0.15, 0.0, **extra)
    d = decide([column(), footing(-0.6), doma])["C1"]
    assert (d.state, d.bottom, d.question) == ("extend", -0.6, None)


def test_12_column_already_on_footing_is_not_asked():
    d = decide([column(z0=-0.6), footing(-0.6)] + ring(0.0))["C1"]
    assert (d.kind, d.state, d.bottom, d.question) == ("lowest", "same", -0.6, None)


def test_13_foundation_below_another_column_floor_is_not_this_columns_foundation():
    girder = box("GIR", "RG1", 18.0, 22.0, -0.3, 0.3, 15.3, 16.0, floor="PH")
    under = ring(-0.4, width=0.3, cx=20.0, prefix="FGP", half=0.3)
    d = decide([column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")] + ring(-0.4) + [girder] + under)
    assert (d["CP"].kind, d["CP"].bottom, d["CP"].question) == ("on_upper", 16.0, None)   # 受け梁の上は聞かない


def test_13b_far_foundation_without_a_girder_is_asked_with_floors_length_and_amount():
    """間に柱のある階（1F）が挟まる基礎梁は延ばさないが、黙らずに「下に離れた基礎」として聞く（挟まる階・延ばす長さ・
    量つき）。延ばす長さ 16.4m は柱の高さ 3.0m を超える（見張りは推奨を付けない）。答え far_foundation で延ばす"""
    under = ring(-0.4, width=0.3, cx=20.0, prefix="FGP", half=0.3)
    members = [column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")] + ring(-0.4) + under
    d = decide(members)["CP"]
    assert (d.kind, d.state, d.bottom) == ("far", "far_foundation", 16.0)
    q = d.question
    assert (q["kind"], q["floors"], q["length_m"], q["story_m"], q["top"]) == ("far_foundation", ["1F"], 16.4, 3.0, -0.4)
    assert (q["area_m2"], q["volume_m3"]) == (39.36, 5.904)   # 16.4 × 周長 2.4・16.4 × 0.36
    extended = decide(members, choices={"CP": CHOICE_FAR})["CP"]
    assert (extended.state, extended.bottom) == ("extend", -0.4)
    assert "間の階を越えて" in extended.reason


def test_13c_partial_basement_column_asks_for_the_deep_beam():
    """一部だけの地下（B1 の柱は別の所）: 地下の無い側の 1F の柱の基礎梁の天端が B1 の高さより下だと、間に B1 が挟まる。
    今までは床板・何も無い扱いで黙って延ばさなかった。延ばす長さ 4.4m は柱の高さ 4.0m を超える"""
    basement = column("CB", x=30.0, z0=-4.0, z1=0.0, floor="B1")
    d = decide([column(), basement] + ring(-4.4))["C1"]
    assert (d.kind, d.state, d.question["kind"], d.question["floors"]) == ("far", "far_foundation", "far_foundation", ["B1"])
    assert (d.question["length_m"], d.question["story_m"]) == (4.4, 4.0)


@pytest.mark.parametrize("top,state,bottom", [(-0.0022, "same", 0.0), (-0.003, "extend", -0.003)])
def test_boundary_reach_225mm(top, state, bottom):
    d = decide([column()] + ring(top))["C1"]
    assert (d.state, d.bottom) == (state, bottom)


def test_upstand_does_not_raise_the_foundation_beam_top():
    upstand = box("FGB", "増打ち", 0.5, 3.5, -0.25, 0.25, -0.4, -0.16, is_upstand=True)
    assert decide([column()] + ring(-0.4) + [upstand])["C1"].bottom == -0.4


# ---- 基礎柱（K1〜K11）: 案件の設定は基準どおり ----

CROSS = [box("FGB", "FG-E", 0.0, 3.5, -0.25, 0.25, -1.9, -0.4), box("FGB", "FG-W", -3.5, 0.0, -0.25, 0.25, -1.9, -0.4),
         box("FGB", "FG-N", -0.25, 0.25, 0.0, 3.5, -1.9, -0.4), box("FGB", "FG-S", -0.25, 0.25, -3.5, 0.0, -1.9, -0.4)]


def std(members, choices=None):
    return decide_columns(members, LOWEST_COLUMN_STANDARD, choices)["C1"]


@pytest.mark.parametrize("label,others", [
    ("K1", CROSS),
    ("K2", [box("FGB", "FG-X", -3.5, 3.5, -0.5, 0.5, -1.9, -0.4)]),
    ("K3", [box("FGB", "FG-S", -3.5, 3.5, -0.8, -0.2, -1.9, -0.4)]),
    ("K6", ring(-0.4, width=0.8)),
])
def test_k_foundation_column_to_lowest_beam_bottom_and_asks_when_no_foundation(label, others):
    d = std([column()] + others)
    assert (d.state, d.bottom) == ("extend", -0.4)
    f = d.foundation_column
    assert (f.top, f.bottom, f.state) == (-0.4, -1.9, "no_foundation")
    assert d.solid_bottom == -1.9
    assert f.question["kind"] == "no_foundation"
    assert (f.question["area_m2"], f.question["volume_m3"]) == (6.0, 1.5)   # 柱の側面の総量（引く前）と体積


def test_k4_deepest_beam_bottom():
    f = std([column(), box("FGB", "FG-E", 0.5, 3.5, -0.25, 0.25, -1.9, -0.4),
             box("FGB", "FG-W", -3.5, -0.5, -0.25, 0.25, -2.3, -0.4)]).foundation_column
    assert (f.bottom, f.state) == (-2.3, "no_foundation")
    assert (f.question["area_m2"], f.question["volume_m3"]) == (7.6, 1.9)


@pytest.mark.parametrize("footing_box,bottom", [
    (box("FND", "F1", -0.5, 0.5, -0.5, 0.5, -2.6, -1.4), -1.4),   # K5a: 上面が基礎梁の下端より上
    (box("FND", "F1", -0.5, 0.5, -0.5, 0.5, -3.0, -2.2), -2.2),   # K5b: 下
])
def test_k5_footing_top_is_foundation_column_bottom(footing_box, bottom):
    f = std([column()] + ring(-0.4) + [footing_box]).foundation_column
    assert (f.bottom, f.state, f.question) == (bottom, "footing", None)


def test_k5_footing_top_at_beam_top_has_no_foundation_column():
    assert std([column()] + ring(-0.4) + [box("FND", "F1", -0.5, 0.5, -0.5, 0.5, -1.2, -0.4)]).foundation_column is None


def test_k7_answered_base_slab_only_has_no_foundation_column():
    d = std([column(), box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, **BASE)])
    assert (d.bottom, d.foundation_column) == (-0.6, None)


def test_k9_mat_foundation_goes_to_beam_bottom_without_asking():
    f = std([column()] + ring(-0.4) + [box("SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, **BASE)]).foundation_column
    assert (f.bottom, f.state, f.question) == (-1.9, "mat", None)


def test_k10_settings_and_column_answer_turn_off_foundation_column():
    assert decide_columns([column()] + CROSS, LOWEST_COLUMN_BEAM_TOP)["C1"].foundation_column is None
    floor = decide_columns([column()] + CROSS, LOWEST_COLUMN_FLOOR)["C1"]
    assert (floor.state, floor.bottom, floor.foundation_column) == ("floor", 0.0, None)
    answered = std([column()] + CROSS, {"C1": CHOICE_NO_FOUNDATION_COLUMN})
    assert (answered.bottom, answered.foundation_column) == (-0.4, None)


def test_k11_column_already_on_beam_top_gets_foundation_column_only():
    d = std([column(z0=-0.4)] + ring(-0.4))
    assert (d.state, d.bottom, d.extension) == ("same", -0.4, 0.0)
    assert (d.foundation_column.bottom, d.foundation_column.state) == (-1.9, "no_foundation")


def test_settings_resolver_defaults_to_standard():
    assert resolve_lowest_column_setting(None) == LOWEST_COLUMN_STANDARD
    assert resolve_lowest_column_setting({"lowest_column_bottom": "bogus"}) == LOWEST_COLUMN_STANDARD
    assert resolve_lowest_column_setting({"lowest_column_bottom": "floor"}) == LOWEST_COLUMN_FLOOR


# ---- 2026-11-14 レビューの直し（守りを外すと落ちる試験）----

def test_zero_height_column_at_the_same_level_is_not_a_column_below():
    """高さ 0 の柱（未計算の候補・下端だけ読む）が同じ位置・同じ高さにあっても、本物の柱を各階柱にしない。
    「下の柱は下端より下から始まる」の条件を外すと、C1 が column_below になり延びず、疑いも出ない"""
    zero = column("C0", z0=0.0, z1=0.0)
    d = decide([column(), zero] + ring(-0.4))["C1"]
    assert (d.kind, d.state, d.bottom) == ("lowest", "extend", -0.4)
    real_below = decide([column(), column("C0", z0=-4.0, z1=0.0)] + ring(-0.4))["C1"]
    assert (real_below.kind, real_below.state) == ("column_below", "not_lowest")


def test_tops_above_the_column_bottom_do_not_make_a_mixed_question():
    """天端の 2 通りは、選べる天端（柱の下端と同じか下）で数える。東の基礎梁の天端 +0.2 は柱の下端より上で選べないので、
    西・南・北の −0.4 の 1 通りだけ: 延ばして聞かない（「一番低い天端」と答えても数量が変わらない問いを出さない）"""
    d = decide([column()] + ring(-0.4, tops={"E": 0.2}))["C1"]
    assert (d.state, d.bottom, d.question) == ("extend", -0.4, None)
    two = decide([column()] + ring(-0.4, tops={"E": 0.2, "W": -0.65}))["C1"]
    assert (two.state, two.bottom) == ("mixed", -0.4)
    assert two.question["tops"] == [-0.65, -0.4]


# ---- 2026-11-14 壁打ちの 7 点（守りを外すと落ちる試験）----

def test_tops_within_the_contact_reach_are_one_top():
    """読取の誤差で 1mm 違う天端は 1 通り（延ばして聞かない）。3mm 違う天端は 2 通り（聞く）。代表は高い方"""
    one = decide([column()] + ring(-0.4, tops={"E": -0.401}))["C1"]
    assert (one.state, one.bottom, one.question) == ("extend", -0.4, None)
    two = decide([column()] + ring(-0.4, tops={"E": -0.403}))["C1"]
    assert (two.state, two.bottom, two.question["tops"]) == ("mixed", -0.4, [-0.403, -0.4])


def test_mixed_tops_question_carries_what_the_answers_change():
    """天端が 2 通りの問いに、答えで立体の下端がどれだけ動くか（答えると何㎡ 変わるか）を出す。
    基礎柱を数えない設定: 一番低い天端まで +0.25m × 周長 4.0、延ばさないと −0.4m × 4.0。
    基準どおりの設定: 基礎柱が基礎梁の一番低い下端 -2.15 まであるので、どちらの天端でも合計は同じ（分け方だけ）。
    延ばさないと基礎柱も無くなり −2.15m × 4.0"""
    members = [column()] + ring(-0.4, tops={"E": -0.65})
    q = decide(members)["C1"].question
    assert (q["area_m2"], q["volume_m3"]) == (1.6, 0.4)                  # 既定（-0.4）で延ばした分
    assert (q["lowest_extra_m2"], q["lowest_extra_m3"], q["floor_less_m2"]) == (1.0, 0.25, 1.6)
    standard = decide_columns(members, LOWEST_COLUMN_STANDARD)["C1"].question
    assert (standard["lowest_extra_m2"], standard["lowest_extra_m3"], standard["floor_less_m2"]) == (0.0, 0.0, 8.6)


def test_overlapping_upper_and_lower_columns_do_not_extend():
    """下の階の柱を梁の天端まで立てた読み（上端 4.1 が上の柱の下端 4.0 より上）でも、上の柱は各階柱（延ばさず聞かない）。
    下の柱の上端を条件にしていると「下に柱がある」に当たらず、ほかの決め方へ落ちる"""
    lower = column("C1", z0=0.0, z1=4.1)
    upper = column("C2", z0=4.0, z1=8.0, floor="2F")
    d = decide([lower, upper] + ring(-0.4))
    assert (d["C2"].kind, d["C2"].state, d["C2"].bottom, d["C2"].question) == ("column_below", "not_lowest", 4.0, None)
    assert d["C1"].bottom == -0.4


def _rotated_beam(name, cx, cy, length, width, angle, top, depth=1.5):
    from shapely import affinity
    from shapely.geometry import box as rect

    shape = affinity.rotate(rect(cx - length / 2, cy - width / 2, cx + length / 2, cy + width / 2), angle, origin=(cx, cy))
    x0, y0, x1, y1 = shape.bounds
    return PlacementMember(id=name, type="FGB", name=name, floor_name="1F", floor_elevation=0.0, x0=x0, x1=x1, y0=y0, y1=y1,
                           z0=top - depth, z1=top, footprint=shape)


def test_oblique_foundation_beam_touching_the_column_is_its_foundation():
    """斜め（20 度）の基礎梁の端が柱の東の面に取り付く: 輪郭で接するので、柱は基礎梁上面まで延びる"""
    from shapely import affinity
    from shapely.geometry import box as rect

    shape = affinity.rotate(rect(0.5, -0.25, 3.5, 0.25), 20, origin=(0.5, 0.0))
    x0, y0, x1, y1 = shape.bounds
    beam = PlacementMember(id="FG-D", type="FGB", name="FG-D", floor_name="1F", floor_elevation=0.0,
                           x0=x0, x1=x1, y0=y0, y1=y1, z0=-1.9, z1=-0.4, footprint=shape)
    d = decide([column(), beam])["C1"]
    assert (d.state, d.bottom) == ("extend", -0.4)


def test_oblique_foundation_beam_near_the_corner_is_not_mistaken_for_touching():
    """45 度の基礎梁の外接矩形は柱に重なるが、輪郭は柱の角から 1.36m 離れる: 基礎にせず、延ばさずに聞く。
    外接矩形（箱）で見ると黙って基礎梁上面まで延びる"""
    beam = _rotated_beam("FG-D", 1.6, 1.6, 4.0, 0.4, -45, -0.4)
    assert beam.x0 < 0.5 and beam.y0 < 0.5           # 外接矩形は柱（0.5 角）に重なる
    d = decide([column(), beam])["C1"]
    assert (d.kind, d.state, d.bottom) == ("nothing", "none", 0.0)
    assert d.question["kind"] == "peers"


def test_rotated_column_uses_its_outline_for_amounts():
    """30 度回した 1.0 × 1.0 の柱: 周長 4.0・面積 1.0 は輪郭で測る（外接矩形の 1.366 角で測らない）"""
    from shapely import affinity
    from shapely.geometry import box as rect

    shape = affinity.rotate(rect(-0.5, -0.5, 0.5, 0.5), 30, origin=(0.0, 0.0))
    x0, y0, x1, y1 = shape.bounds
    rotated = PlacementMember(id="C1", type="COL", name="C1", floor_name="1F", floor_elevation=0.0,
                              x0=x0, x1=x1, y0=y0, y1=y1, z0=0.0, z1=4.0, footprint=shape)
    d = decide([rotated] + ring(-0.4, tops={"E": -0.65}, half=0.62))["C1"]
    assert d.state == "mixed"
    assert (d.question["area_m2"], d.question["volume_m3"]) == (1.6, 0.4)


# ---- 上の階の基礎・設備基礎は柱の基礎にしない（2026-11-22 第 75 回・岐阜の棚で、3 階の設備基礎の答えが 1 階の柱の平面に
#      重なり、基礎柱が消えて基礎梁と柱の数量が変わった。設備基礎は柱の下の基礎ではない） ----

@pytest.mark.parametrize("label,extra", [
    ("above", box("FND", "EQ1", -0.3, 0.3, -0.3, 0.3, 8.0, 8.6, floor="3F")),
    ("equipment_below", box("FND", "EQ2", -0.3, 0.3, -0.3, 0.3, -1.4, -0.8, is_equipment=True)),
])
def test_k10_footing_above_the_column_or_equipment_foundation_is_not_its_footing(label, extra):
    alone = std([column()] + CROSS)
    d = std([column()] + CROSS + [extra])
    assert (d.state, d.bottom, d.solid_bottom) == (alone.state, alone.bottom, alone.solid_bottom) == ("extend", -0.4, -1.9)
    f = d.foundation_column
    assert (f.top, f.bottom, f.state) == (-0.4, -1.9, "no_foundation")


def test_k10_equipment_foundation_alone_does_not_end_a_column():
    """基礎梁の無い柱の下の設備基礎は、独立基礎の上面にならない（柱は何も接しない柱のまま）"""
    alone = std([column()])
    d = std([column(), box("FND", "EQ2", -0.3, 0.3, -0.3, 0.3, -1.4, -0.8, is_equipment=True)])
    assert (d.kind, d.state, d.bottom) == (alone.kind, alone.state, alone.bottom)
