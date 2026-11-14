"""最下階の柱の下端と基礎柱の区間の決め方（純な関数・DB を使わない・2026-11-14）。

期待値は製品のコードを使わない手計算（非公開の置き場 experiments/2026-11-14-drafts/lowest-column/
lowest_column_handcalc.py → expected-11.json・壁打ちが 16:5x までに 46 行を検算）の数を、ここに数で書いたもの。
手計算の部品は読み込まない。型枠と体積の値（17.60㎡ など）は形の計算の試験（test_lowest_column_geometry.py）で見る。
柱 C1 は 1.0×1.0・芯 0,0・今の箱 z 0〜4.0・階 1F。基礎梁は幅 0.5・成 1.5・長さ 3.0 で柱の 4 面で終わる（形ごとに変える）。
"""
from __future__ import annotations

import pytest

from src.services.lowest_column import (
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

FLOORS = {"1F": 0.0, "PH": 16.0}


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


def test_6_penthouse_column_on_roof_slab_is_not_lowest():
    roof = box("SLB", "S-R", 18.0, 22.0, -2.0, 2.0, 15.85, 16.0, floor="PH")
    d = decide([column(), column("CP", x=20.0, size=0.6, z0=16.0, z1=19.0, floor="PH")] + ring(-0.4) + [roof])
    assert (d["CP"].kind, d["CP"].state, d["CP"].bottom, d["CP"].question) == ("on_upper", "not_lowest", 16.0, None)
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
    assert (d.kind, d.bottom) == ("beam_gap", 0.0)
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
    assert (d["CP"].kind, d["CP"].bottom, d["CP"].question) == ("on_upper", 16.0, None)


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
