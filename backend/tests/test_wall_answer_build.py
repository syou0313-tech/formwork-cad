"""壁の質問の答えから 1 枚の壁＋開口の作る値を出す関数（残作業 04 の 2 段目・2026-11-18）。

決め: `docs/plans/2026-11-18-wall03-decisions.md` §1・§6。柱の面から柱の面・下の部材の天端から上の部材の下端の
内法ちょうどの 1 枚の壁＋区間の幅いっぱいの開口。内法が 1 つの箱にならない区間は作らずに聞く。

独立期待値は製品のコードを使わない手計算（柱の面・梁の下端・床板の天端の位置から引き算する）。
最後の試験は、作った値を実際の部材にして全計算へ通し、重なり 0（計算の誤りにならない）と型枠・体積の手計算の一致を見る。
"""
import math
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.services.wall_answer_build import (Box, WallAnswer, WallSection, build_wall_from_answer, members_in_story,
                                          stand_columns_on_feet, story_bounds, thicken_to_wall_face,
                                          end_column_spans)

# 通り 0 と 4.6 に 0.6 角の柱（面は 0.3 と 4.3 → 内法の長さ 4.0）。床板の天端 0・梁の下端 3.0（内法の高さ 3.0）
COLS = [Box(-0.3, 0.3, -0.3, 0.3, 0.0, 3.6), Box(4.3, 4.9, -0.3, 0.3, 0.0, 3.6)]
SLAB = Box(-1.0, 5.6, -2.0, 2.0, -0.2, 0.0)
BEAM = Box(0.3, 4.3, -0.2, 0.2, 3.0, 3.6)
X_SECTION = WallSection("x", line=0.0, start=0.0, end=4.6, thickness=0.2)


def _build(answer, section=X_SECTION, columns=COLS, below=(SLAB,), above=(BEAM,), walls=(), floor_level=0.0):
    # 既定の形の FL は 0（床板の天端と同じ）。腰壁の高さを FL から測る既定の答えでは、壁の下端からと同じ値になる
    return build_wall_from_answer(section, answer, columns=columns, below=below, above=above, walls=walls,
                                  floor_level=floor_level)


@pytest.mark.parametrize("answer, opening", [
    (WallAnswer("koshi", koshi=0.9), {"offset_x": 0.0, "offset_z": 0.9, "width": 4.0, "height": 2.1}),
    (WallAnswer("tare", tare=0.6), {"offset_x": 0.0, "offset_z": 0.0, "width": 4.0, "height": 2.4}),
    (WallAnswer("koshi_tare", koshi=0.9, tare=0.6), {"offset_x": 0.0, "offset_z": 0.9, "width": 4.0, "height": 1.5}),
    (WallAnswer("full"), None),
])
def test_wall_is_the_inner_box_between_column_faces_slab_top_and_beam_bottom(answer, opening):
    got = _build(answer)
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 3.0)
    assert got["wall"] == {"pos_x": 2.3, "pos_y": 0.0, "pos_z": 1.5, "width": 4.0, "depth": 0.2, "height": 3.0}
    assert got["opening"] == opening
    assert got["openings_read"] is (answer.kind != "full")
    assert got["inner"] == {"length": 4.0, "height": 3.0, "bottom": 0.0, "top": 3.0}


def test_y_wall_puts_the_length_in_depth_and_uses_each_column_face():
    # Y の向きの壁（x=5.0）。端の柱の大きさが違う（下 0.6 角・上 0.8 角）→ 面は 0.3 と 5.6
    cols = [Box(4.7, 5.3, -0.3, 0.3, 0.0, 3.5), Box(4.6, 5.4, 5.6, 7.2, 0.0, 3.5)]
    beam = Box(4.8, 5.2, 0.3, 5.6, 2.8, 3.5)
    got = _build(WallAnswer("koshi", koshi=1.1), WallSection("y", line=5.0, start=0.0, end=6.4, thickness=0.15),
                 columns=cols, below=(SLAB, Box(4.0, 6.0, -1.0, 8.0, -0.2, 0.0)), above=(beam,))
    assert got["status"] == "build", got
    assert got["wall"] == {"pos_x": 5.0, "pos_y": 2.95, "pos_z": 1.4, "width": 0.15, "depth": 5.3, "height": 2.8}
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 1.1, "width": 5.3, "height": 1.7}


def test_outer_wall_flush_with_the_column_face_still_ends_at_the_columns():
    # 外周の腰壁（壁の外面が柱の外面にそろう・壁の中心は通りから 0.2 外）。柱は壁の厚さの一部だけを横切る
    got = _build(WallAnswer("koshi", koshi=1.0),
                 WallSection("x", line=0.2, start=0.0, end=4.6, thickness=0.2),
                 above=(Box(0.3, 4.3, -0.2, 0.3, 3.0, 3.6),))
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, 0.1, 0.3, 0.0, 3.0)


def test_slab_and_beam_with_the_same_top_cover_the_bottom_together():
    below = (Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(2.0, 5.6, -0.3, 0.3, -0.8, 0.0))
    assert _build(WallAnswer("full"), below=below)["status"] == "build"


@pytest.mark.parametrize("kwargs, code", [
    # 端に柱が無い（終わりの通りの柱が無い）
    ({"columns": COLS[:1]}, "no_column_face"),
    # 柱が壁の厚さの帯を横切らない（壁が柱から離れた所を通る）
    ({"section": WallSection("x", line=0.6, start=0.0, end=4.6, thickness=0.2)}, "no_column_face"),
    # 区間の途中に柱
    ({"columns": COLS + [Box(2.0, 2.4, -0.2, 0.2, 0.0, 3.6)]}, "middle_column"),
    # 梁が区間の一部だけ・残りは床板の下端（高さが違う）
    ({"above": (Box(0.3, 2.0, -0.2, 0.2, 3.0, 3.6), Box(-1.0, 5.6, -2.0, 2.0, 3.45, 3.6))}, "uneven_top"),
    # 梁の下端が区間の中で変わる（2 本の梁のせいが違う）
    ({"above": (Box(0.3, 2.0, -0.2, 0.2, 3.0, 3.6), Box(2.0, 4.3, -0.2, 0.2, 2.9, 3.6))}, "uneven_top"),
    # 梁の幅が壁より狭い（壁の上の一部が空く）
    ({"above": (Box(0.3, 4.3, -0.05, 0.05, 3.0, 3.6),)}, "uneven_top"),
    ({"above": ()}, "no_top"),
    ({"below": ()}, "no_bottom"),
    # 床の天端が区間の中で変わり、高い方の部材が低い天端まで届かない（壁の下に空きが残る段差。届く段差は 1 枚で
    # 立てる・2026-11-23 第 89 回の試験 test_stepped_bottom_*）
    ({"below": (Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(2.0, 5.6, -2.0, 2.0, 0.05, 0.15))}, "uneven_bottom"),
    # 端の柱が梁の下端まで無い
    ({"columns": [COLS[0], Box(4.3, 4.9, -0.3, 0.3, 0.0, 2.5)]}, "short_column"),
    # 既にある壁と重なる（再回答で作り直す時は、呼ぶ側が自分の壁を外して渡す）
    ({"walls": (Box(1.0, 2.0, -0.1, 0.1, 0.0, 3.0),)}, "existing_wall"),
])
def test_sections_that_are_not_one_inner_box_are_asked_not_built(kwargs, code):
    # 上の下端が変わる形は、腰壁の答えなら腰壁の部分だけで作る（2026-11-23 第 88 回）ので、1 枚を聞くことは全高の答えで見る
    answer = WallAnswer("full") if code == "uneven_top" else WallAnswer("koshi", koshi=0.9)
    got = _build(answer, **kwargs)
    assert got["status"] == "ask", got
    assert got["code"] == code, got
    assert got["reason"]
    if code == "uneven_top":
        koshi = _build(WallAnswer("koshi", koshi=0.9), **kwargs)
        assert koshi["status"] == "build" and koshi["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9), koshi
        assert koshi["koshi_only"]["full_code"] == "uneven_top"


# 段A の A-4 AI の壁と二重に数えない（計画 `docs/plans/2026-11-19-rules-first-plan.md` A-4・2026-11-19）
# 既定の形の内法: 長さ 4.0（0.3〜4.3）・高さ 3.0（0〜3.0）。面積は壁の片面（長さ×高さ・m²）。
# 覆う＝答えの壁の形（内法から開口を引いた所）を既にある壁が覆い、覆わない所も、答えの形の外へはみ出す所も、
# 接する幅（2.25mm）より細い切れ端しか無い。区間の中の既にある壁は、内法の外（柱の中・床板や梁の中）を見ない。
@pytest.mark.parametrize("answer, wall, target", [
    # 全高の答え・AI の壁は通り芯から通り芯（柱の中まで）・床板と梁の中まで → 内法で切ると全部を覆う
    (WallAnswer("full"), Box(0.0, 4.6, -0.1, 0.1, -0.2, 3.6), 12.0),
    # AI の壁の端が柱の面に 1mm 届かない（接する幅より細い）→ 覆う
    (WallAnswer("full"), Box(0.3, 4.299, -0.1, 0.1, 0.0, 3.0), 12.0),
    # 腰壁の答え（0.9）と AI の腰壁（高さ 0.9）→ 開口の所は答えの形に入らないので、腰壁だけで覆う（4.0×0.9）
    (WallAnswer("koshi", koshi=0.9), Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9), 3.6),
    # 壁の中心が 50mm ずれて読まれた AI の壁（厚さの一部が重なる）も同じ壁
    (WallAnswer("full"), Box(0.3, 4.3, -0.05, 0.15, 0.0, 3.0), 12.0),
])
def test_existing_wall_covering_the_answered_shape_is_counted_once_and_not_built(answer, wall, target):
    got = _build(answer, walls=(wall,))
    assert got["status"] == "covered", got
    assert got["code"] == "existing_wall_covers" and got["reason"]
    cover = got["cover"]
    assert cover["walls"] == 1
    assert cover["target_m2"] == pytest.approx(target)
    assert cover["covered_m2"] == pytest.approx(target, abs=0.005)
    assert cover["missing_m2"] == pytest.approx(0.0, abs=0.005) and cover["extra_m2"] == 0.0
    assert "wall" not in got and "opening" not in got      # 作る値を返さない（二重に数えない）


def test_two_existing_walls_meeting_end_to_end_cover_the_section_together():
    walls = (Box(0.0, 2.0, -0.1, 0.1, 0.0, 3.0), Box(2.0, 4.6, -0.1, 0.1, 0.0, 3.0))
    got = _build(WallAnswer("full"), walls=walls)
    assert got["status"] == "covered", got
    assert got["cover"]["walls"] == 2 and got["cover"]["covered_m2"] == pytest.approx(12.0)


@pytest.mark.parametrize("answer, wall, cover", [
    # 一部: AI の壁が 1.0〜2.0 だけ（全高）→ 覆う 3.0・覆わない 9.0
    (WallAnswer("full"), Box(1.0, 2.0, -0.1, 0.1, 0.0, 3.0),
     {"target_m2": 12.0, "covered_m2": 3.0, "missing_m2": 9.0, "extra_m2": 0.0}),
    # AI の壁の端が柱の面に 10mm 届かない（接する幅より太い）→ 覆わない 0.01×3.0
    (WallAnswer("full"), Box(0.3, 4.29, -0.1, 0.1, 0.0, 3.0),
     {"target_m2": 12.0, "covered_m2": 11.97, "missing_m2": 0.03, "extra_m2": 0.0}),
    # 腰壁の答え（0.9）に AI の全高の壁 → 答えの形は覆うが、開口の所（4.0×2.1）へはみ出す＝答えと食い違う
    (WallAnswer("koshi", koshi=0.9), Box(0.3, 4.3, -0.1, 0.1, 0.0, 3.0),
     {"target_m2": 3.6, "covered_m2": 3.6, "missing_m2": 0.0, "extra_m2": 8.4}),
    # 全高の答えに AI の腰壁（0.9）→ 覆わない 4.0×2.1
    (WallAnswer("full"), Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9),
     {"target_m2": 12.0, "covered_m2": 3.6, "missing_m2": 8.4, "extra_m2": 0.0}),
])
def test_existing_wall_partly_covering_is_asked_with_the_missing_and_extra_areas(answer, wall, cover):
    got = _build(answer, walls=(wall,))
    assert got["status"] == "ask" and got["code"] == "existing_wall", got
    assert {k: got["cover"][k] for k in cover} == pytest.approx(cover)
    assert got["cover"]["walls"] == 1


def test_existing_wall_outside_the_section_does_not_stop_building():
    # 重なり 0: 隣の通りの壁（y=2.0）・同じ通りの隣の区間（柱の向こう 4.9〜8.0）・上の階の壁（z 3.6〜）
    walls = (Box(0.3, 4.3, 1.9, 2.1, 0.0, 3.0), Box(4.9, 8.0, -0.1, 0.1, 0.0, 3.0), Box(0.3, 4.3, -0.1, 0.1, 3.6, 6.6))
    got = _build(WallAnswer("full"), walls=walls)
    assert got["status"] == "build", got
    assert got["wall"]["width"] == 4.0 and got["wall"]["height"] == 3.0


def test_short_column_answer_says_which_end_and_how_much_is_missing():
    # 終わりの端の柱が 0.4 から 2.5 まで（壁の内法 0〜3.0）→ 下に 0.4・上に 0.5 空く。始まりの端は高さ全体にある
    got = _build(WallAnswer("koshi", koshi=0.9), columns=[COLS[0], Box(4.3, 4.9, -0.3, 0.3, 0.4, 2.5)])
    assert got["code"] == "short_column", got
    assert got["short"] == [{"end": "end", "below": 0.4, "above": 0.5}]
    assert got["inner"] == {"bottom": 0.0, "top": 3.0}


# 柱と梁の仕口（2026-11-23 第 80 回）: 壁の下の梁・床板が FL−10・FL−100 で、柱の平面を直交する梁（天端 FL＝柱の下端）が
# 横切る。柱のコンクリートは仕口（その梁の下端 −0.7）まで続くので、壁の端の面は柱に当たる（端の柱が短い、で聞かない）
JOINT_BEAMS = (Box(-0.2, 0.2, -2.0, 2.0, -0.7, 0.0), Box(4.4, 4.8, -2.0, 2.0, -0.7, 0.0))


@pytest.mark.parametrize("drop", [0.01, 0.1])
def test_wall_below_the_column_foot_ends_on_the_column_through_the_cross_beam_joint(drop):
    under = Box(0.3, 4.3, -0.15, 0.15, -0.7, -drop)          # 壁の下の梁（天端 FL−drop）
    got = _build(WallAnswer("koshi", koshi=0.9), below=(under, *JOINT_BEAMS))
    assert got["status"] == "build", got
    # 手計算: 内法の下端は壁の下の梁の天端 −drop・上端は梁の下端 3.0。長さは柱の面の間 4.0
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, -drop, 3.0)
    # 柱の下端（0）から仕口の下端（−0.7）まで閉じた端を残す（根拠）
    assert got["joint_closed"] == [{"end": "start", "from": 0.0, "to": -0.7}, {"end": "end", "from": 0.0, "to": -0.7}]


@pytest.mark.parametrize("below", [
    # 仕口の梁の天端が柱の下端から接する幅より離れる（−0.01）: つながらない → 聞く
    (Box(0.3, 4.3, -0.15, 0.15, -0.7, -0.05), Box(-0.2, 0.2, -2.0, 2.0, -0.7, -0.01),
     Box(4.4, 4.8, -2.0, 2.0, -0.7, -0.01)),
    # 柱の平面に重ならない梁（柱の脇）: 仕口にならない → 聞く
    (Box(0.3, 4.3, -0.15, 0.15, -0.7, -0.05), Box(-0.9, -0.5, -2.0, 2.0, -0.7, 0.0),
     Box(5.1, 5.5, -2.0, 2.0, -0.7, 0.0)),
    # 仕口の梁の下端（−0.03）が壁の下端（−0.05）より上: 閉じ切らない → 聞く
    (Box(0.3, 4.3, -0.15, 0.15, -0.7, -0.05), Box(-0.2, 0.2, -2.0, 2.0, -0.03, 0.0),
     Box(4.4, 4.8, -2.0, 2.0, -0.03, 0.0)),
])
def test_column_end_without_a_joint_down_to_the_wall_bottom_is_still_asked(below):
    got = _build(WallAnswer("koshi", koshi=0.9), below=below)
    assert got["code"] == "short_column", got
    assert {s["end"] for s in got["short"]} == {"start", "end"}


# 上の階の柱（下端は FL＝0）。床板の天端が FL−10（凡例）の時、柱は床板の上に立つ。1 つ下の階の高さは −3.5
FL10_SLAB = Box(-1.0, 5.6, -2.0, 2.0, -0.21, -0.01)


def test_upper_column_stands_on_the_slab_10mm_below_floor_level_and_the_wall_is_built():
    cols, n = stand_columns_on_feet(COLS, [FL10_SLAB], story_floor=-3.5)
    assert n == 2
    assert cols == [Box(-0.3, 0.3, -0.3, 0.3, -0.01, 3.6), Box(4.3, 4.9, -0.3, 0.3, -0.01, 3.6)]
    # 下げる前は端の柱が短い（下に 10mm 空く）・下げた後は作れる（手計算: 内法 −0.01〜3.0・長さ 4.0）
    assert _build(WallAnswer("koshi", koshi=0.9), below=(FL10_SLAB,))["code"] == "short_column"
    got = _build(WallAnswer("koshi", koshi=0.9), columns=cols, below=(FL10_SLAB,))
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, -0.01, 3.0)
    # 腰壁 0.9 は FL（0）から（既定・軸組図の寸法の書き方）→ 壁の下端（FL−10）から 0.91・開口の高さ 3.01 − 0.91 = 2.1
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 0.91, "width": 4.0, "height": 2.1}
    assert got["koshi_datum"] == {"from": "floor", "bottom_from_floor": -0.01}
    # 壁の下端から測る答えを選ぶと、前の決めの値（0.9・開口の高さ 3.01 − 0.9 = 2.11）
    got = _build(WallAnswer("koshi", koshi=0.9, koshi_from="bottom"), columns=cols, below=(FL10_SLAB,))
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 0.9, "width": 4.0, "height": 2.11}
    assert got["koshi_datum"] == {"from": "bottom", "bottom_from_floor": -0.01}


@pytest.mark.parametrize("below, story_floor", [
    ((FL10_SLAB,), None),                                       # 一番低い階: 最下階の柱の決めに任せ、ここでは下げない
    ((Box(-1.0, 5.6, -2.0, 2.0, -3.85, -3.65),), -3.5),          # 1 階分下の床板（天端が下の階の高さより下）は足元でない
    ((Box(-1.0, 5.6, -2.0, 2.0, -3.7, -3.5),), -3.5),            # 天端が下の階の高さちょうど（1 階分下の梁・床板）
    ((Box(-1.0, 5.6, 0.5, 2.0, -0.21, -0.01),), -3.5),           # 床板が柱の平面の下に無い（壁の脇だけ）
    ((FL10_SLAB, Box(-0.3, 4.9, -0.2, 0.2, -0.6, 0.0)), -3.5),   # 一番高い足元が柱の下端ちょうど（梁の天端 FL）
    ((Box(-1.0, 5.6, -2.0, 2.0, -0.2, 0.05),), -3.5),            # 天端が柱の下端より上（足元でない）
])
def test_column_is_not_lowered_without_a_foot_in_the_same_story(below, story_floor):
    cols, n = stand_columns_on_feet(COLS, list(below), story_floor=story_floor)
    assert n == 0
    assert cols == COLS


def test_column_stands_on_the_highest_foot_only():
    # 床板 FL−10 と、その下の梁（天端 FL−60）: 一番高い足元（床板）まで。梁まで延ばさない
    beam = Box(-0.3, 4.9, -0.2, 0.2, -0.66, -0.06)
    cols, n = stand_columns_on_feet(COLS[:1], [beam, FL10_SLAB], story_floor=-3.5)
    assert (n, cols[0].z0) == (1, -0.01)


# 階の中に絞る（計画 §11）: 壁のある階の高さ 0・1 つ下の階 −3.5・次の階 4.0。下の階の床板（天端 −3.5）・
# 次の階の上の梁（下端 4.3）は 1 階分離れた面
LOWER_SLAB = Box(-1.0, 5.6, -2.0, 2.0, -3.7, -3.5)
UPPER_BEAM = Box(0.3, 4.3, -0.2, 0.2, 4.3, 5.0)


@pytest.mark.parametrize("below, above, code", [
    ((LOWER_SLAB,), (BEAM,), "no_bottom"),     # 絞らないと下の階の床板の天端 −3.5 を拾い、端の柱が短い
    ((SLAB,), (UPPER_BEAM,), "no_top"),        # 絞らないと次の階の上の梁の下端 4.3 を拾い、端の柱が短い
])
def test_faces_one_story_away_are_asked_as_missing(below, above, code):
    assert _build(WallAnswer("full"), below=below, above=above)["code"] == "short_column"
    kept_below, kept_above, dropped = members_in_story(below, above, story_floor=-3.5, next_floor=4.0)
    assert dropped == {"below": len(below) - len(kept_below), "above": len(above) - len(kept_above)}
    assert sum(dropped.values()) == 1
    assert _build(WallAnswer("full"), below=kept_below, above=kept_above)["code"] == code


def test_members_of_the_story_are_kept_and_the_wall_is_built():
    # 同じ階の床板（天端 0）・FL−10 の床板・次の階の床を受ける梁（下端 3.0）と次の階の床板（下端 3.8）は残す。
    # 下の階の床板・次の階の上の梁だけを外し、作る値は絞る前と同じ（手計算: 内法 0〜3.0・長さ 4.0）
    next_slab = Box(-1.0, 5.6, -2.0, 2.0, 3.8, 4.0)
    below, above, dropped = members_in_story([SLAB, FL10_SLAB, LOWER_SLAB], [BEAM, next_slab, UPPER_BEAM],
                                             story_floor=-3.5, next_floor=4.0)
    assert (below, above, dropped) == ([SLAB, FL10_SLAB], [BEAM, next_slab], {"below": 1, "above": 1})
    got = _build(WallAnswer("koshi", koshi=0.9), below=below, above=above)
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 3.0)


@pytest.mark.parametrize("member, side, kept", [
    (Box(-1.0, 5.6, -2.0, 2.0, -3.7, -3.499), "below", False),   # 天端が下の階の高さ＋1mm（接する幅の中）は下の階の床
    (Box(-1.0, 5.6, -2.0, 2.0, -3.7, -3.497), "below", True),    # ＋3mm（接する幅の外）は残す
    (Box(0.3, 4.3, -0.2, 0.2, 3.999, 4.6), "above", False),      # 下端が次の階の高さ−1mm（接する幅の中）は次の階の部材
    (Box(0.3, 4.3, -0.2, 0.2, 3.997, 4.6), "above", True),       # −3mm（接する幅の外）は残す
])
def test_story_bounds_use_the_contact_reach(member, side, kept):
    below, above = ([member], []) if side == "below" else ([], [member])
    got_below, got_above, _ = members_in_story(below, above, story_floor=-3.5, next_floor=4.0)
    assert (got_below if side == "below" else got_above) == ([member] if kept else [])


def test_lowest_and_highest_story_are_not_narrowed():
    # 一番低い階の下（基礎）・一番高い階の上（屋根）は絞らない
    below, above, dropped = members_in_story([LOWER_SLAB], [UPPER_BEAM], story_floor=None, next_floor=None)
    assert (below, above, dropped) == ([LOWER_SLAB], [UPPER_BEAM], {"below": 0, "above": 0})


@pytest.mark.parametrize("elevation, floors, bounds", [
    (5.0, [-0.4, 0.0, 5.0, 9.5], (0.0, 9.5)),     # 2 階: 下の境は 1 階・上の境は 3 階
    (0.0, [-0.4, 0.0, 5.0, 9.5], (None, 5.0)),    # 1 階: 1 つ下が一番低い基礎の階なので下は絞らない
    (0.0, [0.0, 5.0], (None, 5.0)),               # 基礎の階が無い案件の 1 階（一番低い階）も同じ
    (9.5, [-0.4, 0.0, 5.0, 9.5], (5.0, None)),    # 一番高い階: 上は絞らない
])
def test_story_bounds_leave_the_foundation_under_the_first_floor(elevation, floors, bounds):
    assert story_bounds(elevation, floors) == bounds


def test_first_floor_wall_on_foundation_beams_is_still_built():
    # 基礎の階 −0.4（基礎梁の天端）・1 階 0・2 階 5.0。1 階の壁は基礎梁の天端 −0.4 から（柱は最下階の柱の決めで −0.4 から）
    fgb = Box(-0.3, 4.9, -0.2, 0.2, -1.4, -0.4)
    cols = [Box(c.x0, c.x1, c.y0, c.y1, -0.4, c.z1) for c in COLS]
    story_floor, next_floor = story_bounds(0.0, [-0.4, 0.0, 5.0])
    below, above, dropped = members_in_story([fgb], [BEAM], story_floor=story_floor, next_floor=next_floor)
    assert dropped == {"below": 0, "above": 0}
    got = _build(WallAnswer("full"), columns=cols, below=below, above=above)
    assert got["status"] == "build", got
    assert got["inner"]["bottom"] == -0.4
    # 2 階の壁からは、同じ基礎梁は 1 階分離れた面（外す）
    story_floor, next_floor = story_bounds(5.0, [-0.4, 0.0, 5.0])
    assert members_in_story([fgb], [], story_floor=story_floor, next_floor=next_floor)[2] == {"below": 1, "above": 0}


def test_walls_touching_only_at_the_ends_do_not_block():
    # 隣の区間の壁は柱の向こう側（接しも重なりもしない）・直交する壁が柱の面の外で接する
    walls = (Box(4.9, 8.9, -0.1, 0.1, 0.0, 3.0), Box(-0.1, 0.1, 0.3, 4.0, 0.0, 3.0))
    assert _build(WallAnswer("full"), walls=walls)["status"] == "build"


@pytest.mark.parametrize("answer, code", [
    (WallAnswer("koshi"), "bad_height"),
    (WallAnswer("koshi", koshi=-0.5), "bad_height"),
    (WallAnswer("koshi", koshi=math.nan), "bad_height"),
    (WallAnswer("koshi_tare", koshi=0.9), "bad_height"),
    (WallAnswer("tare", tare=0.0), "bad_height"),
    (WallAnswer("koshi", koshi=3.0), "no_opening_height"),
    (WallAnswer("koshi_tare", koshi=2.0, tare=1.0), "no_opening_height"),
    (WallAnswer("parapet", koshi=0.6), "unknown_kind"),  # type: ignore[arg-type]
])
def test_answers_that_leave_no_opening_or_are_not_heights_are_asked_again(answer, code):
    got = _build(answer)
    assert (got["status"], got["code"]) == ("ask", code), got


# --- 腰壁の高さの基準（計画 §18）。軸組図の寸法は FL から（岐阜 43 頁: 1 階の 1,150 は 1FL から・壁は基礎梁の天端 1FL−400 から立つ）
# 手計算の形: 1 階の壁が基礎梁の天端（FL−0.4）から梁の下端 3.0 まで（内法の高さ 3.4・長さ 4.0）
FOOTING_BEAM = Box(0.3, 4.3, -0.3, 0.3, -1.4, -0.4)
FOOTING_COLS = [Box(-0.3, 0.3, -0.3, 0.3, -1.4, 3.6), Box(4.3, 4.9, -0.3, 0.3, -1.4, 3.6)]


@pytest.mark.parametrize("answer, offset_z, height", [
    # FL から 1.15 → 壁の下端から 0.4 + 1.15 = 1.55・開口 3.4 − 1.55 = 1.85
    (WallAnswer("koshi", koshi=1.15), 1.55, 1.85),
    # 壁の下端から 1.15 を選ぶ → 開口 3.4 − 1.15 = 2.25（同じ答えの数で開口が 0.4 下がる＝FL を基準にする理由）
    (WallAnswer("koshi", koshi=1.15, koshi_from="bottom"), 1.15, 2.25),
    # 腰壁＋垂壁: FL から 1.15・梁の下から 0.6 → 開口 3.4 − 1.55 − 0.6 = 1.25
    (WallAnswer("koshi_tare", koshi=1.15, tare=0.6), 1.55, 1.25),
    # 垂壁だけは FL に関わらない（梁の下から）
    (WallAnswer("tare", tare=0.6), 0.0, 2.8),
])
def test_koshi_height_is_measured_from_floor_level_unless_the_bottom_is_chosen(answer, offset_z, height):
    got = _build(answer, columns=FOOTING_COLS, below=(FOOTING_BEAM,))
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, -0.4, 3.0)
    assert got["opening"] == {"offset_x": 0.0, "offset_z": offset_z, "width": 4.0, "height": height}
    assert got["koshi_datum"] == {"from": answer.koshi_from, "bottom_from_floor": -0.4}


def test_koshi_from_floor_needs_the_floor_level_and_a_top_above_the_wall_bottom():
    # FL が分からなければ、FL から測る腰壁は作らずに聞く（垂壁・全高・壁の下端から測る腰壁は作れる）
    assert _build(WallAnswer("koshi", koshi=0.9), floor_level=None)["code"] == "no_floor_level"
    assert _build(WallAnswer("koshi", koshi=0.9), floor_level=math.nan)["code"] == "no_floor_level"
    assert _build(WallAnswer("tare", tare=0.6), floor_level=None)["status"] == "build"
    assert _build(WallAnswer("tare", tare=0.6), floor_level=math.nan)["koshi_datum"]["bottom_from_floor"] is None
    assert _build(WallAnswer("full"), floor_level=None)["koshi_datum"] == {"from": "floor", "bottom_from_floor": None}
    assert _build(WallAnswer("koshi", koshi=0.9, koshi_from="bottom"), floor_level=None)["opening"]["offset_z"] == 0.9
    # 壁の下端が FL より 1.0 上（FL＝−1.0）で、FL から 0.9 → 腰壁の上端が壁の下端より下＝聞き直す
    got = _build(WallAnswer("koshi", koshi=0.9), floor_level=-1.0)
    assert (got["code"], got["bottom_from_floor"]) == ("koshi_below_bottom", 1.0)
    # 境: FL から 1.0 ちょうどは壁の下端と同じ高さ＝腰壁が残らない・1.002 は残る（0.002 > 判定の幅 0.001）
    assert _build(WallAnswer("koshi", koshi=1.0), floor_level=-1.0)["code"] == "koshi_below_bottom"
    assert _build(WallAnswer("koshi", koshi=1.002), floor_level=-1.0)["opening"]["offset_z"] == 0.002
    # FL の上の高さが内法を超える（FL＝−0.4・FL から 3.4 → 壁の下端から 3.0）＝開口が残らない
    assert _build(WallAnswer("koshi", koshi=3.4), floor_level=-0.4)["code"] == "no_opening_height"
    assert _build(WallAnswer("koshi", koshi=0.9, koshi_from="fl"))["code"] == "unknown_koshi_from"  # type: ignore[arg-type]


def test_heights_of_the_other_kind_are_ignored():
    # 腰壁の答えに垂壁の高さが残っていても使わない（種類が正）
    assert _build(WallAnswer("koshi", koshi=0.9, tare=5.0))["opening"]["height"] == 2.1


# ---------------------------------------------------------------------------------------------
# 作った値を実際の部材にして全計算へ通す（重なり 0 → 計算の誤りにならない・型枠と体積が手計算と一致）
# ---------------------------------------------------------------------------------------------
def _member(floor, name, mtype, b: Box):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=mtype, width=round(b.x1 - b.x0, 4),
                  depth=round(b.y1 - b.y0, 4), height=round(b.z1 - b.z0, 4), pos_x=round((b.x0 + b.x1) / 2, 4),
                  pos_y=round((b.y0 + b.y1) / 2, 4), pos_z=round((b.z0 + b.z1) / 2, 4), is_confirmed=True)


@pytest.mark.parametrize("answer, floor_level, form, volume", [
    # 手計算: 型枠 = 2 ×（4.0 × 3.0 − 開口）・体積 = 0.2 ×（4.0 × 3.0 − 開口）
    (WallAnswer("koshi", koshi=0.9), 0.0, 2 * (12.0 - 4.0 * 2.1), 0.2 * (12.0 - 4.0 * 2.1)),
    # FL が壁の下端より 0.4 上（基礎梁の天端から立つ壁の形）: 腰壁 FL から 0.9 → 下端から 1.3・開口 3.0 − 1.3 = 1.7
    (WallAnswer("koshi", koshi=0.9), 0.4, 2 * (12.0 - 4.0 * 1.7), 0.2 * (12.0 - 4.0 * 1.7)),
    (WallAnswer("tare", tare=0.6), 0.0, 2 * (12.0 - 4.0 * 2.4), 0.2 * (12.0 - 4.0 * 2.4)),
    (WallAnswer("koshi_tare", koshi=0.9, tare=0.6), 0.0, 2 * (12.0 - 4.0 * 1.5), 0.2 * (12.0 - 4.0 * 1.5)),
    (WallAnswer("full"), 0.0, 2 * 12.0, 0.2 * 12.0),
])
async def test_built_wall_and_opening_calculate_without_overlap_errors(
    answer, floor_level, form, volume, async_db_session, test_organization, test_user,
):
    db = async_db_session
    project = Project(id=uuid4(), name=f"答えの壁 {answer.kind}", organization_id=test_organization.id,
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    db.add_all([_member(floor, f"C{i}", "COL", c) for i, c in enumerate(COLS)]
               + [_member(floor, "S1", "SLB", SLAB), _member(floor, "G1", "GIR", BEAM)])
    got = _build(answer, floor_level=floor_level)
    assert got["status"] == "build", got
    wall = Member(id=uuid4(), floor_id=floor.id, name="W", type="WAL", is_confirmed=True, **got["wall"])
    db.add(wall)
    await db.flush()
    if got["opening"]:
        o = got["opening"]
        db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name="答えの開口", shape="rect",
                       area=round(o["width"] * o["height"], 6), **o))
    await db.commit()

    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    result = await EstimationService.calculate_project(db, project.id)
    row = {r["member_id"]: r for r in result["results"]}[str(wall.id)]
    b_volume = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                                 {"id": wall.id})).scalar_one()
    assert row["has_error"] is False, row["reasons"]
    assert row["net_area"] == pytest.approx(round(form, 2)), row["reasons"]
    assert areas.get(wall.id) == pytest.approx(form, abs=1e-6)
    assert row["concrete_volume"] == pytest.approx(round(volume, 3)), row["reasons"]
    assert b_volume == pytest.approx(volume, abs=1e-6)


# --- 腰壁面までの増打ち（描き方の知識 32・注記「外周部の柱梁は、腰壁面まで増打ち」「腰壁面は、柱芯より 730」） ---------
# 通り芯 y=0 の外周（外は +y）。1.0 角の柱（通り 0 と 8・面は 0.5 と 7.5）、梁は通り芯をまたぐ幅 0.7（-0.25〜0.45）。
# 腰壁 0.15 は外の面が腰壁面（柱芯より 0.73）→ 0.58〜0.73。柱の面（0.5）とも梁の面（0.45）とも離れている。
FACE = 0.73
PERIM_COLS = [Box(-0.5, 0.5, -0.5, 0.5, -0.8, 3.8), Box(7.5, 8.5, -0.5, 0.5, -0.8, 3.8)]
PERIM_BEAM_ABOVE = Box(0.5, 7.5, -0.25, 0.45, 3.0, 3.8)
PERIM_BEAM_BELOW = Box(0.5, 7.5, -0.25, 0.45, -0.8, 0.0)
INNER_SLAB = Box(0.5, 7.5, -6.0, 0.45, -0.15, 0.0)
PERIM_SECTION = WallSection("x", line=0.655, start=0.0, end=8.0, thickness=0.15)
# 壁に直交して外周の梁で止まる小梁（通り芯をまたぐが、壁と同じ向きに走らない）。延ばすと下端 3.2 が壁の上に混ざる
CROSS_BEAM_ABOVE = Box(3.9, 4.1, -6.0, 0.2, 3.2, 3.8)


def _thickened(section=PERIM_SECTION, grid_line=0.0, face=FACE):
    cols, n_cols = thicken_to_wall_face(PERIM_COLS, section, grid_line=grid_line, face=face)
    above, n_above = thicken_to_wall_face([PERIM_BEAM_ABOVE, CROSS_BEAM_ABOVE], section, grid_line=grid_line, face=face,
                                          along_only=True)
    below, n_below = thicken_to_wall_face([PERIM_BEAM_BELOW], section, grid_line=grid_line, face=face, along_only=True)
    return cols, above, below + [INNER_SLAB], (n_cols, n_above, n_below)


def test_wall_at_the_wall_face_needs_the_thickening_to_find_column_faces():
    plain = _build(WallAnswer("koshi", koshi=0.65), PERIM_SECTION, columns=PERIM_COLS,
                   below=(PERIM_BEAM_BELOW, INNER_SLAB), above=(PERIM_BEAM_ABOVE,))
    assert plain["status"] == "ask" and plain["code"] == "no_column_face"


def test_thickened_columns_and_beams_reach_the_wall_face_and_the_wall_is_the_inner_box():
    cols, above, below, counts = _thickened()
    assert counts == (2, 1, 1)
    # 厚さの向きだけ壁の外の面（0.73）まで延びる。長さの向き・高さは変わらない
    assert [v for c in cols for v in c.__dict__.values()] == pytest.approx(
        [-0.5, 0.5, -0.5, 0.73, -0.8, 3.8, 7.5, 8.5, -0.5, 0.73, -0.8, 3.8])
    assert tuple(above[0].__dict__.values()) == pytest.approx((0.5, 7.5, -0.25, 0.73, 3.0, 3.8))
    assert above[1] == CROSS_BEAM_ABOVE
    got = _build(WallAnswer("koshi", koshi=0.65), PERIM_SECTION, columns=cols, below=below, above=above)
    assert got["status"] == "build", got
    # 手計算: 柱の面 0.5〜7.5（7.0）・下の梁の天端 0.0〜上の梁の下端 3.0（3.0）・厚さ 0.58〜0.73
    assert got["box"] == Box(0.5, 7.5, 0.58, 0.73, 0.0, 3.0)
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 0.65, "width": 7.0, "height": 2.35}


def test_thickening_goes_to_the_negative_side_and_along_y():
    # 外が -x の Y の向きの壁（通り芯 x=10）。柱 0.8 角（y=0 と 6）、壁は 9.27〜9.42
    cols = [Box(9.6, 10.4, -0.4, 0.4, 0.0, 3.5), Box(9.6, 10.4, 5.6, 6.4, 0.0, 3.5)]
    section = WallSection("y", line=9.345, start=0.0, end=6.0, thickness=0.15)
    got, n = thicken_to_wall_face(cols, section, grid_line=10.0, face=FACE)
    assert n == 2
    assert [v for c in got for v in c.__dict__.values()] == pytest.approx(
        [9.27, 10.4, -0.4, 0.4, 0.0, 3.5, 9.27, 10.4, 5.6, 6.4, 0.0, 3.5])


@pytest.mark.parametrize("section, grid_line, face, why", [
    (WallSection("x", line=0.9, start=0.0, end=8.0, thickness=0.15), 0.0, FACE, "壁の中心が注記の距離の外"),
    (WallSection("x", line=0.0, start=0.0, end=8.0, thickness=0.15), 0.0, FACE, "通り芯をまたぐ壁（通りの上の壁）"),
    (PERIM_SECTION, 0.0, 0.0, "注記の距離が無い"),
    (PERIM_SECTION, 0.0, float("nan"), "注記の距離が数でない"),
    (WallSection("x", line=0.655, start=0.0, end=8.0, thickness=float("nan")), 0.0, FACE, "壁の厚さが無い"),
])
def test_thickening_is_not_assumed_outside_the_note(section, grid_line, face, why):
    got, n = thicken_to_wall_face(PERIM_COLS, section, grid_line=grid_line, face=face)
    assert (got, n) == (PERIM_COLS, 0), why


def test_members_off_the_grid_line_are_not_thickened():
    # 通り芯をまたがない箱（内側の小梁・隣の通りの柱）は延ばさない
    inner_beam = Box(0.5, 7.5, -3.2, -2.8, 3.0, 3.6)
    got, n = thicken_to_wall_face([inner_beam], PERIM_SECTION, grid_line=0.0, face=FACE)
    assert (got, n) == ([inner_beam], 0)


# 通り芯から内側へ寄って読まれた外周の梁（描き方の知識 33・反省の台帳 27・計画 §26・2026-11-23 第 86 回）。
# 梁の幅 0.65 の芯が通り芯 0 から内へ 0.54 寄った（-0.865〜-0.215）。通り芯をまたがないが、端の柱（-0.5〜0.5）に重なる
OFF_BEAM_BELOW = Box(0.5, 7.5, -0.865, -0.215, -0.8, 0.0)
OFF_BEAM_ABOVE = Box(0.5, 7.5, -0.865, -0.215, 3.0, 3.8)


def test_end_column_spans_are_the_columns_on_the_grid_line_at_the_section_ends():
    # 通り芯をまたぐ端の柱だけ。隣の通り（y=-8）の柱・区間の途中の柱は入らない
    other = [Box(-0.5, 0.5, -8.5, -7.5, -0.8, 3.8), Box(3.5, 4.5, -0.5, 0.5, -0.8, 3.8)]
    assert end_column_spans(PERIM_COLS + other, PERIM_SECTION, grid_line=0.0) == [(-0.5, 0.5), (-0.5, 0.5)]


def test_beam_read_off_the_grid_line_is_thickened_when_it_frames_into_the_end_columns():
    spans = end_column_spans(PERIM_COLS, PERIM_SECTION, grid_line=0.0)
    # 柱の範囲を渡さない時は今までどおり延ばさない（通り芯をまたがない）
    assert thicken_to_wall_face([OFF_BEAM_BELOW], PERIM_SECTION, grid_line=0.0, face=FACE, along_only=True) == \
        ([OFF_BEAM_BELOW], 0)
    got, n = thicken_to_wall_face([OFF_BEAM_BELOW, OFF_BEAM_ABOVE], PERIM_SECTION, grid_line=0.0, face=FACE,
                                  along_only=True, framing=spans)
    assert n == 2
    # 読んだ梁の面（-0.865）から壁の外の面（0.73）まで。長さの向き・高さは変わらない
    assert tuple(got[0].__dict__.values()) == pytest.approx((0.5, 7.5, -0.865, 0.73, -0.8, 0.0))
    assert tuple(got[1].__dict__.values()) == pytest.approx((0.5, 7.5, -0.865, 0.73, 3.0, 3.8))
    built = _build(WallAnswer("koshi", koshi=0.65), PERIM_SECTION,
                   columns=thicken_to_wall_face(PERIM_COLS, PERIM_SECTION, grid_line=0.0, face=FACE)[0],
                   below=(got[0], INNER_SLAB), above=(got[1],))
    assert built["status"] == "build", built
    # 手計算: 柱の面 0.5〜7.5・下の梁の天端 0.0〜上の梁の下端 3.0・厚さ 0.58〜0.73（梁が通り芯の上の時と同じ壁）
    assert built["box"] == Box(0.5, 7.5, 0.58, 0.73, 0.0, 3.0)


@pytest.mark.parametrize("beam, along_only, why", [
    (Box(0.5, 7.5, -3.2, -2.8, 3.0, 3.6), True, "端の柱に重ならない内側の小梁"),
    (Box(3.9, 4.1, -6.0, -0.2, 3.2, 3.8), True, "壁に直交して柱の範囲に入る梁（壁の向きに走らない）"),
    (Box(0.5, 7.5, -0.865, -0.215, 3.0, 3.8), False, "柱を延ばす呼び方（梁でない）では柱の範囲を使わない"),
])
def test_column_spans_do_not_thicken_other_members(beam, along_only, why):
    spans = end_column_spans(PERIM_COLS, PERIM_SECTION, grid_line=0.0)
    got, n = thicken_to_wall_face([beam], PERIM_SECTION, grid_line=0.0, face=FACE, along_only=along_only,
                                  framing=spans)
    assert (got, n) == ([beam], 0), why


def test_member_already_reaching_the_wall_face_is_left_as_is():
    flush = Box(-0.5, 0.5, -0.5, 0.73, 0.0, 3.6)
    got, n = thicken_to_wall_face([flush], PERIM_SECTION, grid_line=0.0, face=FACE)
    assert (got, n) == ([flush], 0)


def test_uneven_faces_report_each_level_and_its_share():
    # 上の梁の下端が 2.9（2.0〜4.3）と 3.0（0.3〜2.0）。内法の長さ 4.0 のうち 2.3 と 1.7（近い順＝低い方から）
    got = _build(WallAnswer("full"), above=(Box(0.3, 2.0, -0.2, 0.2, 3.0, 3.6), Box(2.0, 4.3, -0.2, 0.2, 2.9, 3.6)))
    assert got["code"] == "uneven_top"
    assert got["levels"] == [{"z": 2.9, "share": 0.575}, {"z": 3.0, "share": 0.425}]
    # 一番近い面（2.9）が覆わない所は、始めの柱の面から 1.7 の長さ・壁の厚さいっぱい
    assert got["gaps"] == [{"from": 0.0, "length": 1.7, "width": 0.2, "thin": False}]
    # 下の床板が区間の 3/4 だけ（0.3〜3.3）。残りは面が無い
    got = _build(WallAnswer("full"), below=(Box(0.3, 3.3, -2.0, 2.0, -0.2, 0.0),))
    assert got["code"] == "uneven_bottom"
    assert got["levels"] == [{"z": 0.0, "share": 0.75}, {"z": None, "share": 0.25}]
    assert got["gaps"] == [{"from": 3.0, "length": 1.0, "width": 0.2, "thin": False}]


def test_gaps_report_each_piece_along_and_across():
    # 下の床板の両端が柱の面から 3mm・2mm 手前で止まる。切れ端は 2 つ（位置の順）。3mm は接する幅（2.25mm）を超えるが、
    # 始めの柱の際の何も無い空き（柱 0.6 より短い）なのでつなぐ（2026-11-22・end_gap）
    got = _build(WallAnswer("full"), below=(Box(0.303, 4.298, -2.0, 2.0, -0.2, 0.0),))
    assert got["status"] == "build"
    assert got["bridged"]["bottom"] == [{"from": 0.0, "length": 0.003, "width": 0.2, "thin": False, "end_gap": "start"},
                                        {"from": 3.998, "length": 0.002, "width": 0.2, "thin": True}]
    # 区間の途中（2 枚の床板の継ぎ目）の 3mm も、意図して空けるすき間（20mm）より短い何も無い継ぎ目なのでつなぐ
    # （2026-11-23 に決めを改めた。前は聞いていた）。継ぎ目が 25mm なら聞き、切れ端の位置と大きさを出す
    got = _build(WallAnswer("full"), below=(Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(2.003, 5.6, -2.0, 2.0, -0.2, 0.0)))
    assert got["status"] == "build"
    assert got["bridged"]["bottom"] == [{"from": 1.7, "length": 0.003, "width": 0.2, "thin": False, "seam": True}]
    got = _build(WallAnswer("full"), below=(Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(2.025, 5.6, -2.0, 2.0, -0.2, 0.0)))
    assert got["code"] == "uneven_bottom"
    assert got["gaps"] == [{"from": 1.7, "length": 0.025, "width": 0.2, "thin": False}]
    # 壁の厚さの片側 5mm だけ梁の幅が足りない（Y の向きの区間では along が Y・width が X）
    y_section = WallSection("y", line=0.0, start=0.0, end=4.6, thickness=0.2)
    y_cols = [Box(-0.3, 0.3, -0.3, 0.3, 0.0, 3.6), Box(-0.3, 0.3, 4.3, 4.9, 0.0, 3.6)]
    got = _build(WallAnswer("full"), section=y_section, columns=y_cols, below=(Box(-2.0, 2.0, -1.0, 5.6, -0.2, 0.0),),
                 above=(Box(-0.095, 0.2, 0.3, 4.3, 3.0, 3.6),))
    assert got["code"] == "uneven_top"
    assert got["gaps"] == [{"from": 0.0, "length": 4.0, "width": 0.005, "thin": False}]


Y_SECTION = WallSection("y", line=0.0, start=0.0, end=4.6, thickness=0.2)
Y_COLS = [Box(-0.3, 0.3, -0.3, 0.3, 0.0, 3.6), Box(-0.3, 0.3, 4.3, 4.9, 0.0, 3.6)]
Y_SLAB = Box(-2.0, 2.0, -1.0, 5.6, -0.2, 0.0)
Y_BEAM = Box(-0.2, 0.2, 0.3, 4.3, 3.0, 3.6)


@pytest.mark.parametrize("below, above, bridged", [
    # 床板の端が柱の面から 2mm 手前で止まる（接する幅の中）。下の面は続いているとみなす。すき間の下に別の高さがあっても同じ
    ((Box(-2.0, 2.0, -1.0, 4.298, -0.2, 0.0),), (Y_BEAM,),
     {"bottom": [{"from": 3.998, "length": 0.002, "width": 0.2, "thin": True}], "top": []}),
    ((Box(-2.0, 2.0, -1.0, 4.298, -0.2, 0.0), Box(-2.0, 2.0, 4.0, 5.6, -0.6, -0.4)), (Y_BEAM,),
     {"bottom": [{"from": 3.998, "length": 0.002, "width": 0.2, "thin": True}], "top": []}),
    # 2 本の梁の継ぎ目に 1mm のすき間（区間の途中）
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.3, 2.0, 3.0, 3.6), Box(-0.2, 0.2, 2.001, 4.3, 3.0, 3.6)),
     {"bottom": [], "top": [{"from": 1.7, "length": 0.001, "width": 0.2, "thin": True}]}),
    # 梁の幅が壁の厚さの片側 2mm だけ足りない（壁の長さいっぱいの細い帯）
    ((Y_SLAB,), (Box(-0.098, 0.2, 0.3, 4.3, 3.0, 3.6),),
     {"bottom": [], "top": [{"from": 0.0, "length": 4.0, "width": 0.002, "thin": True}]}),
    # L 字の細い切れ端（端の 2mm と片側の 2mm がつながる）も細い（角に入る正方形の一辺が 2mm。丸い円で測ると角で
    # 直径 2.34mm になり聞いてしまうので、軸に平行な箱どうしのすき間として測る）
    ((Y_SLAB,), (Box(-0.098, 0.2, 0.3, 4.298, 3.0, 3.6),),
     {"bottom": [], "top": [{"from": 0.0, "length": 4.0, "width": 0.2, "thin": True}]}),
])
def test_gaps_within_the_contact_reach_are_bridged(below, above, bridged):
    got = _build(WallAnswer("full"), section=Y_SECTION, columns=Y_COLS, below=below, above=above)
    assert got["status"] == "build", got
    assert got["inner"] == {"length": 4.0, "height": 3.0, "bottom": 0.0, "top": 3.0}
    assert got["box"] == Box(-0.1, 0.1, 0.3, 4.3, 0.0, 3.0)
    assert got["bridged"] == bridged


@pytest.mark.parametrize("below, above, code, why", [
    ((Y_SLAB,), (Box(-0.0975, 0.2, 0.3, 4.3, 3.0, 3.6),), "uneven_top", "片側の 2.5mm の帯"),
    # 同じ高さの 2 本の梁の継ぎ目が 20mm 以上（意図して空けるすき間＝構造スリットの大きさ。下の継ぎ目の試験の境目）
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.3, 2.0, 3.0, 3.6), Box(-0.2, 0.2, 2.02, 4.3, 3.0, 3.6)), "uneven_top", "継ぎ目の 20mm"),
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.3, 2.0, 3.0, 3.6), Box(-0.2, 0.2, 2.025, 4.3, 3.0, 3.6)), "uneven_top", "継ぎ目の 25mm"),
    # 細い切れ端と太い切れ端が両方ある時は聞く（細い方もつながない。高い方の床板は低い天端 −0.2 まで届かない）
    ((Box(-2.0, 2.0, 0.4, 4.299, -0.1, 0.0), Box(-2.0, 2.0, -1.0, 0.4, -0.4, -0.2)), (Y_BEAM,), "uneven_bottom",
     "端の 1mm と始めの 100mm"),
])
def test_gaps_wider_than_the_contact_reach_are_asked(below, above, code, why):
    got = _build(WallAnswer("full"), section=Y_SECTION, columns=Y_COLS, below=below, above=above)
    assert got["status"] == "ask" and got["code"] == code, why
    assert any(not g["thin"] for g in got["gaps"]), why


# --- 区間の途中の継ぎ目（2026-11-23・優先表 C5 の ② 地上の壁の残り）---------------------------------------------------
# 同じ高さの 2 本の梁（床板）が、区間の途中で数 mm 離れて読まれる（岐阜の読み直しで 2.6〜4.3mm・24 区間。前の読みで 10 区間）。
# 建物で意図して空けるすき間（構造スリット・エキスパンションジョイント）は 20mm 以上（`calculation_constants` の CONTACT_GAP_M の説明）
# なので、区間の途中（どちらの端にも届かない）で、壁の向きの長さが 20mm 未満、空きに何の部材も無い切れ端は、面が続いているとみなして
# 作る。つないだ切れ端は bridged に ``seam``: True を付けて残す（黙ってつながない）。部材の接続の決まり（2.25mm）は変えない。
@pytest.mark.parametrize("below, above, bridged", [
    # 上の 2 本の梁の継ぎ目 4mm（前は聞いていた）
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.3, 2.0, 3.0, 3.6), Box(-0.2, 0.2, 2.004, 4.3, 3.0, 3.6)),
     {"bottom": [], "top": [{"from": 1.7, "length": 0.004, "width": 0.2, "thin": False, "seam": True}]}),
    # 上の継ぎ目 2.5mm（接する幅をわずかに超える）
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.3, 2.0, 3.0, 3.6), Box(-0.2, 0.2, 2.0025, 4.3, 3.0, 3.6)),
     {"bottom": [], "top": [{"from": 1.7, "length": 0.0025, "width": 0.2, "thin": False, "seam": True}]}),
    # 下の 2 枚の床板の継ぎ目 19.9mm（20mm の手前）
    ((Box(-2.0, 2.0, -1.0, 2.0, -0.2, 0.0), Box(-2.0, 2.0, 2.0199, 5.6, -0.2, 0.0)), (Y_BEAM,),
     {"bottom": [{"from": 1.7, "length": 0.0199, "width": 0.2, "thin": False, "seam": True}], "top": []}),
])
def test_empty_seams_shorter_than_an_intended_gap_are_bridged(below, above, bridged):
    got = _build(WallAnswer("full"), section=Y_SECTION, columns=Y_COLS, below=below, above=above)
    assert got["status"] == "build", got
    assert got["inner"] == {"length": 4.0, "height": 3.0, "bottom": 0.0, "top": 3.0}
    assert got["box"] == Box(-0.1, 0.1, 0.3, 4.3, 0.0, 3.0)
    assert got["bridged"] == bridged


@pytest.mark.parametrize("kwargs, code, why", [
    # 継ぎ目の下に別の高さの部材がある（段差。何も無い空きではない）
    ({"below": (Box(-2.0, 2.0, -1.0, 2.0, -0.2, 0.0), Box(-2.0, 2.0, 2.01, 5.6, -0.2, 0.0),
                Box(-2.0, 2.0, 1.99, 2.02, -0.5, -0.3))}, "uneven_bottom", "10mm の継ぎ目の下に天端 −0.3 の部材"),
    # 継ぎ目の両側の高さが違う（一番近い面が片側だけ）で、高い方の床板が低い天端 −0.05 まで届かない
    ({"below": (Box(-2.0, 2.0, -1.0, 2.0, -0.03, 0.0), Box(-2.0, 2.0, 2.004, 5.6, -0.25, -0.05))}, "uneven_bottom",
     "4mm の継ぎ目の先が 50mm 低い"),
    # 細い継ぎ目と途中の 100mm の空きが両方ある時は聞く
    ({"above": (Box(-0.2, 0.2, 0.3, 1.0, 3.0, 3.6), Box(-0.2, 0.2, 1.004, 2.0, 3.0, 3.6),
                Box(-0.2, 0.2, 2.1, 4.3, 3.0, 3.6))}, "uneven_top", "4mm の継ぎ目と 100mm の空き"),
])
def test_seams_that_are_not_empty_or_between_one_level_are_still_asked(kwargs, code, why):
    args = {"below": (Y_SLAB,), "above": (Y_BEAM,), **kwargs}
    got = _build(WallAnswer("full"), section=Y_SECTION, columns=Y_COLS, **args)
    assert got["status"] == "ask" and got["code"] == code, why


# --- 端の柱の際の空き（2026-11-22・優先表 C5）----------------------------------------------------------------------
# 壁の下・上の梁や床板が、端の柱の面の手前で止まって読まれ、柱の面との間に何も無い所が残る（読取の位置の差・計画
# `docs/plans/2026-11-18-wall03-decisions.md` §10・§20。岐阜で 2.6〜6.4mm と 112〜295mm）。梁は柱に取り付くので、
# 端の柱の際の空きで、その柱の壁の向きの大きさ（Y_COLS は 0.6）より短く、空きに何の部材も無い物は、面が柱の面まで
# 続くとみなして作る（閾値を新しく決めず、同じ区間の柱の大きさで測る。袖壁の ``band_reaches_column_place`` と同じ物差し）。
# つないだ空きは bridged に ``end_gap``（start／end）を付けて残す（黙ってつながない）。
@pytest.mark.parametrize("below, above, bridged", [
    # 下の床板が終わりの柱の面から 2.5mm 手前で止まる（接する幅を超えるが、柱の際の何も無い空き）
    ((Box(-2.0, 2.0, -1.0, 4.2975, -0.2, 0.0),), (Y_BEAM,),
     {"bottom": [{"from": 3.9975, "length": 0.0025, "width": 0.2, "thin": False, "end_gap": "end"}], "top": []}),
    # 上の梁が始めの柱の面から 150mm 離れて始まる（梁の端の読みがずれた・§20 の 112〜152mm）
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.45, 4.3, 3.0, 3.6),),
     {"bottom": [], "top": [{"from": 0.0, "length": 0.15, "width": 0.2, "thin": False, "end_gap": "start"}]}),
    # 両端に空き（始め 4mm・終わり 300mm）。どちらも柱の大きさより短い
    ((Box(-2.0, 2.0, 0.304, 4.0, -0.2, 0.0),), (Y_BEAM,),
     {"bottom": [{"from": 0.0, "length": 0.004, "width": 0.2, "thin": False, "end_gap": "start"},
                 {"from": 3.7, "length": 0.3, "width": 0.2, "thin": False, "end_gap": "end"}], "top": []}),
    # 梁の幅が壁の厚さの片側だけ足りない所が、柱の際の 190mm だけ（§20 の 4 階 XA4 の形）
    ((Y_SLAB,), (Box(-0.2, 0.2, 0.3, 4.11, 3.0, 3.6), Box(-0.06, 0.2, 4.11, 4.3, 3.0, 3.6)),
     {"bottom": [], "top": [{"from": 3.81, "length": 0.19, "width": 0.04, "thin": False, "end_gap": "end"}]}),
])
def test_empty_gaps_against_an_end_column_shorter_than_the_column_are_bridged(below, above, bridged):
    got = _build(WallAnswer("full"), section=Y_SECTION, columns=Y_COLS, below=below, above=above)
    assert got["status"] == "build", got
    assert got["inner"] == {"length": 4.0, "height": 3.0, "bottom": 0.0, "top": 3.0}
    assert got["box"] == Box(-0.1, 0.1, 0.3, 4.3, 0.0, 3.0)
    assert got["bridged"] == bridged


@pytest.mark.parametrize("kwargs, code, why", [
    # 空きが柱の大きさ（0.6）以上
    ({"below": (Box(-2.0, 2.0, -1.0, 3.7, -0.2, 0.0),)}, "uneven_bottom", "終わりの柱の際の 600mm"),
    # 空きが区間の途中（柱の際でない）
    ({"below": (Box(-2.0, 2.0, -1.0, 2.0, -0.2, 0.0), Box(-2.0, 2.0, 2.1, 5.6, -0.2, 0.0))}, "uneven_bottom",
     "途中の 100mm"),
    # 柱の際の空きの下に別の高さの部材がある（段差。何も無い空きではない。高い方の床板は −0.2 まで届かない）
    ({"below": (Box(-2.0, 2.0, 0.4, 5.6, -0.1, 0.0), Box(-2.0, 2.0, -1.0, 0.4, -0.4, -0.2))}, "uneven_bottom",
     "始めの 100mm の下に天端 −0.2 の部材"),
    # 壁の長さいっぱいの片側の帯（両端に届く・柱の大きさより長い）
    ({"above": (Box(-0.0975, 0.2, 0.3, 4.3, 3.0, 3.6),)}, "uneven_top", "片側の 2.5mm の帯"),
])
def test_gaps_that_are_not_empty_end_gaps_shorter_than_the_column_are_still_asked(kwargs, code, why):
    args = {"below": (Y_SLAB,), "above": (Y_BEAM,), **kwargs}
    got = _build(WallAnswer("full"), section=Y_SECTION, columns=Y_COLS, **args)
    assert got["status"] == "ask" and got["code"] == code, why
    assert all("end_gap" not in g for g in got["gaps"]), why


def test_end_gap_at_the_free_end_of_a_sleeve_wall_is_not_bridged():
    # 袖壁（終わりに柱が無い）。柱の無い端の空きは、柱の大きさで測れないのでつながない
    section = WallSection("y", line=0.0, start=0.0, end=4.6, thickness=0.2, band_from=0.3, band_to=1.5, band_gap=0.0)
    got = _build(WallAnswer("full"), section=section, columns=Y_COLS[:1],
                 below=(Box(-2.0, 2.0, -1.0, 1.4, -0.2, 0.0),), above=(Y_BEAM,))
    assert got["status"] == "ask" and got["code"] == "uneven_bottom", got


# --- 袖壁（段A の 6・2026-11-19）: 片端に柱の面があり、もう片端は帯の端で止まる ---------------------------------------
# 区間は通り 0〜4.6。柱は通り 0 だけ（面 0.3）。帯は 0.3〜1.5 → 壁は柱の面 0.3 から帯の端 1.5 まで（内法の長さ 1.2）。
# 帯の端が、反対の端の柱の面と同じだけ通りに近い所（4.6 − 0.3 = 4.3）まで来ていれば、柱の読み落としの疑いとして聞く。
def _sleeve(start=0.0, end=4.6, band=(0.3, 1.5), gap=0.0):
    return WallSection("x", line=0.0, start=start, end=end, thickness=0.2, band_from=band[0], band_to=band[1],
                       band_gap=gap)


@pytest.mark.parametrize("columns, band, box, free", [
    (COLS[:1], (0.3, 1.5), Box(0.3, 1.5, -0.1, 0.1, 0.0, 3.0), {"end": "end", "at": 1.5, "from_grid": 3.1}),
    # 帯が柱の中（通り）から描かれていても、柱の側の端は柱の面
    (COLS[:1], (0.0, 1.5), Box(0.3, 1.5, -0.1, 0.1, 0.0, 3.0), {"end": "end", "at": 1.5, "from_grid": 3.1}),
    # 鏡の形: 柱は通り 4.6 だけ（面 4.3）。帯 3.1〜4.3 → 壁 3.1〜4.3
    (COLS[1:], (3.1, 4.3), Box(3.1, 4.3, -0.1, 0.1, 0.0, 3.0), {"end": "start", "at": 3.1, "from_grid": 3.1}),
])
def test_sleeve_wall_runs_from_the_column_face_to_the_band_end(columns, band, box, free):
    got = _build(WallAnswer("full"), _sleeve(band=band), columns=columns)
    assert got["status"] == "build", got
    assert got["box"] == box
    assert got["inner"]["length"] == pytest.approx(1.2)
    assert got["free_end"] == free


def test_sleeve_wall_with_koshi_has_an_opening_as_wide_as_the_sleeve():
    got = _build(WallAnswer("koshi", koshi=0.9), _sleeve(), columns=COLS[:1])
    assert got["status"] == "build", got
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 0.9, "width": 1.2, "height": 2.1}


@pytest.mark.parametrize("kwargs, why", [
    # 帯が、柱があれば面になる所（通りから 0.3）まで届く → 柱の読み落としの疑い
    ({"section": _sleeve(band=(0.3, 4.3))}, "band_reaches_column_place"),
    ({"section": _sleeve(band=(0.3, 4.6))}, "band_reaches_column_place"),
    # 帯が途中で接する幅（2.25mm）より広く途切れる → どこまでが壁か分からない
    ({"section": _sleeve(gap=0.5)}, "band_gap"),
    # 帯の端に別の部材が接する（直交する壁・通りの外の柱）→ 端の面が空いていない
    ({"walls": (Box(1.5, 1.7, -2.0, 2.0, 0.0, 3.0),)}, "touches_member"),
    ({"columns": COLS[:1] + [Box(1.5, 1.9, -0.2, 0.2, 0.0, 3.6)]}, "touches_member"),
    # 帯の端が柱の面より手前 → 長さが残らない
    ({"section": _sleeve(band=(0.0, 0.3))}, "no_clear_length"),
])
def test_sleeve_wall_is_asked_when_the_band_end_is_not_a_free_end(kwargs, why):
    kwargs = {"section": _sleeve(), "columns": COLS[:1], **kwargs}
    got = _build(WallAnswer("full"), **kwargs)
    assert got["status"] == "ask", got
    if why == "no_clear_length":
        assert got["code"] == "no_clear_length"
    else:
        assert got["code"] == "no_column_face" and got["free_end"]["why"] == why, got


def test_sleeve_needs_the_band_extent_and_a_column_on_one_end():
    # 帯の範囲を持たない区間（棚の道具の人の通りの区間など）は今までどおり聞く
    assert _build(WallAnswer("full"), columns=COLS[:1])["code"] == "no_column_face"
    # 両端に柱が無い → 袖壁ではない
    got = _build(WallAnswer("full"), _sleeve(), columns=())
    assert got["code"] == "no_column_face" and got["missing"] == ["start", "end"] and "free_end" not in got


async def test_sleeve_wall_calculates_with_the_free_end_face(async_db_session, test_organization, test_user):
    # 手計算: 型枠 = 両面 2 × 1.2 × 3.0 ＋ 帯の端の小口 0.2 × 3.0 = 7.8（柱の側の端は柱が先なので数えない）・
    # 体積 = 0.2 × 1.2 × 3.0 = 0.72
    db = async_db_session
    project = Project(id=uuid4(), name="答えの袖壁", organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    db.add_all([_member(floor, "C0", "COL", COLS[0]), _member(floor, "S1", "SLB", SLAB),
                _member(floor, "G1", "GIR", BEAM)])
    got = _build(WallAnswer("full"), _sleeve(), columns=COLS[:1])
    assert got["status"] == "build", got
    wall = Member(id=uuid4(), floor_id=floor.id, name="W", type="WAL", is_confirmed=True, **got["wall"])
    db.add(wall)
    await db.commit()

    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    result = await EstimationService.calculate_project(db, project.id)
    row = {r["member_id"]: r for r in result["results"]}[str(wall.id)]
    assert row["has_error"] is False, row["reasons"]
    assert row["net_area"] == pytest.approx(7.8), row["reasons"]
    assert areas.get(wall.id) == pytest.approx(7.8, abs=1e-6)
    assert row["concrete_volume"] == pytest.approx(0.72), row["reasons"]


# --- 垂壁の部分だけで作る（2026-11-22・優先表 C5。床から梁の下までの 1 枚が作れない垂壁） -------------------------------
# 1 枚＋下の開口と同じ数量になる時だけ作る: 型枠 2 × 長さ × 垂壁の高さ（開口の見込は加算しない・壁の底面は数えない）
STEP_SLABS = (Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(2.0, 5.6, -2.0, 2.0, -0.05, 0.15))   # 床の天端 0 と 0.15
# 柱の無い内側の垂壁: 通り 0 と 4.6 に直交する梁（幅 0.4・下端 2.8）、壁の上を走る梁（下端 3.0）
CROSS_BEAMS = [Box(-0.2, 0.2, -2.0, 2.0, 2.8, 3.6), Box(4.4, 4.8, -2.0, 2.0, 2.8, 3.6)]
TOP_BEAM = Box(0.2, 4.4, -0.2, 0.2, 3.0, 3.6)


def test_tare_with_an_uneven_floor_below_is_built_as_the_hanging_part_only():
    got = _build(WallAnswer("tare", tare=0.6), below=STEP_SLABS)
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, 2.4, 3.0)
    assert got["wall"]["height"] == 0.6 and got["opening"] is None and got["openings_read"] is True
    assert got["inner"] == {"length": 4.0, "height": 0.6, "bottom": 2.4, "top": 3.0}
    # 下の開口は一番高い天端（0.15）から測る: 4.0 × 2.25 = 9.0㎡
    assert got["tare_only"] == {"opening_below_m": 2.25, "opening_m2": 9.0, "below_top": 0.15, "below_from": "member",
                                "ends": {"start": "column", "end": "column"}, "full_code": "uneven_bottom"}


def test_tare_without_columns_ends_at_the_faces_of_the_crossing_beams():
    got = _build(WallAnswer("tare", tare=0.2), columns=[], above=[TOP_BEAM, *CROSS_BEAMS])
    assert got["status"] == "build", got
    assert got["box"] == Box(0.2, 4.4, -0.1, 0.1, 2.8, 3.0)
    assert got["tare_only"]["ends"] == {"start": "member", "end": "member"}
    assert got["tare_only"]["full_code"] == "no_column_face"
    # 直交する梁が垂壁の高さの全体に無い（梁の下端 2.8 ＞ 垂壁の下端 2.4）→ もとの理由で聞き、垂壁だけの理由を添える
    deep = _build(WallAnswer("tare", tare=0.6), columns=[], above=[TOP_BEAM, *CROSS_BEAMS])
    assert (deep["status"], deep["code"], deep["tare_only"]["code"]) == ("ask", "no_column_face", "end_not_covering")


def test_tare_against_a_column_that_does_not_reach_the_floor_is_built():
    # 終わりの端の柱が 0.4 から上（床まで無い）→ 1 枚は short_column。垂壁（2.4〜3.0）は柱が覆う
    got = _build(WallAnswer("tare", tare=0.6), columns=[COLS[0], Box(4.3, 4.9, -0.3, 0.3, 0.4, 3.6)])
    assert got["status"] == "build" and got["tare_only"]["full_code"] == "short_column", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, 2.4, 3.0)


def test_tare_with_a_small_opening_below_is_asked_unless_the_project_threshold_is_lower():
    # 垂壁 2.75 → 下端 0.25・下の天端 0.15 → 開口 4.0 × 0.1 = 0.4㎡ ≤ 0.5（1 枚＋開口では開口を引かない）
    got = _build(WallAnswer("tare", tare=2.75), below=STEP_SLABS)
    assert (got["status"], got["code"], got["tare_only"]["code"]) == ("ask", "uneven_bottom", "small_opening"), got
    assert got["tare_only"]["opening_m2"] == 0.4
    lower = build_wall_from_answer(X_SECTION, WallAnswer("tare", tare=2.75), columns=COLS, below=STEP_SLABS,
                                   above=(BEAM,), floor_level=0.0, opening_threshold=0.3)
    assert lower["status"] == "build", lower
    # 垂壁の下端が下の天端以下 → 開口が無い
    none = _build(WallAnswer("tare", tare=2.9), below=STEP_SLABS)
    assert none["tare_only"]["code"] == "no_opening_height"


@pytest.mark.parametrize("kwargs, code, tare_code", [
    # 区間の途中に、垂壁の高さに入る柱（端は直交する梁）
    ({"columns": [Box(2.1, 2.5, -0.2, 0.2, 0.0, 3.0)], "above": [TOP_BEAM, *CROSS_BEAMS]}, "no_column_face",
     "middle_member"),
    # 区間の途中に、上の梁より深い直交する梁 → 上の下端が変わる（高さで分けて聞く）
    ({"columns": [], "above": [TOP_BEAM, *CROSS_BEAMS, Box(2.1, 2.5, -2.0, 2.0, 2.5, 3.6)]}, "no_column_face",
     "uneven_top"),
    # 上に梁も床板も無い
    ({"above": (), "below": STEP_SLABS}, "uneven_bottom", "no_top"),
    # 端に柱も直交する梁も無い
    ({"columns": [], "above": [TOP_BEAM]}, "no_column_face", "no_end_face"),
    # 下に部材も FL も無い（下の開口の大きさが分からない）
    ({"below": (), "floor_level": None}, "no_bottom", "no_bottom"),
])
def test_tare_that_cannot_be_the_hanging_part_alone_keeps_the_first_question(kwargs, code, tare_code):
    got = _build(WallAnswer("tare", tare=0.2), **kwargs)
    assert (got["status"], got["code"]) == ("ask", code), got
    assert got["tare_only"]["code"] == tare_code, got


def test_only_tare_answers_fall_back_and_tare_with_one_inner_box_keeps_the_opening_form():
    # 腰壁・腰壁＋垂壁は垂壁だけの形へ回らない。STEP_SLABS の高い方の床板（下端 −0.05）は低い天端 0 まで届くので、
    # 段の上に一番低い天端から 1 枚で立てる（2026-11-23 第 89 回）。届かない段は聞く（下の 2 行）
    koshi = _build(WallAnswer("koshi", koshi=0.9), below=STEP_SLABS)
    assert koshi["status"] == "build" and koshi["bottom_steps"]["from"] == 0.0 and "tare_only" not in koshi
    both = _build(WallAnswer("koshi_tare", koshi=0.9, tare=0.6), below=STEP_SLABS)
    assert both["status"] == "build" and both["bottom_steps"]["from"] == 0.0 and "tare_only" not in both
    floating = (STEP_SLABS[0], Box(2.0, 5.6, -2.0, 2.0, 0.05, 0.15))
    koshi = _build(WallAnswer("koshi", koshi=0.9), below=floating)
    assert koshi["code"] == "uneven_bottom" and "tare_only" not in koshi
    both = _build(WallAnswer("koshi_tare", koshi=0.9, tare=0.6), below=floating)
    assert both["code"] == "uneven_bottom" and "tare_only" not in both
    plain = _build(WallAnswer("tare", tare=0.6))
    assert plain["opening"] is not None and "tare_only" not in plain


@pytest.mark.parametrize("case", ["uneven_floor", "between_beams"])
async def test_hanging_part_alone_calculates_like_the_wall_with_the_opening(
    case, async_db_session, test_organization, test_user,
):
    """垂壁だけの箱の型枠と体積が、1 枚＋開口の手計算（2 × 長さ × 垂壁・厚さ × 長さ × 垂壁）と A・B の両方で一致する"""
    db = async_db_session
    project = Project(id=uuid4(), name=f"垂壁だけ {case}", organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    if case == "uneven_floor":
        columns, below, above, tare, length = COLS, STEP_SLABS, [BEAM], 0.6, 4.0
    else:
        columns, below, above, tare, length = [], (SLAB,), [TOP_BEAM, *CROSS_BEAMS], 0.2, 4.2
    got = _build(WallAnswer("tare", tare=tare), columns=columns, below=below, above=above)
    assert got["status"] == "build" and got["opening"] is None, got
    db.add_all([_member(floor, f"C{i}", "COL", c) for i, c in enumerate(columns)]
               + [_member(floor, f"S{i}", "SLB", s) for i, s in enumerate(below)]
               + [_member(floor, f"G{i}", "GIR", b) for i, b in enumerate(above)])
    wall = Member(id=uuid4(), floor_id=floor.id, name="W", type="WAL", is_confirmed=True, **got["wall"])
    db.add(wall)
    await db.commit()

    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    result = await EstimationService.calculate_project(db, project.id)
    row = {r["member_id"]: r for r in result["results"]}[str(wall.id)]
    b_volume = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                                 {"id": wall.id})).scalar_one()
    form, volume = 2 * length * tare, 0.2 * length * tare
    assert row["has_error"] is False, row["reasons"]
    assert row["net_area"] == pytest.approx(round(form, 2)), row["reasons"]
    assert areas.get(wall.id) == pytest.approx(form, abs=1e-6)
    assert row["concrete_volume"] == pytest.approx(round(volume, 3)), row["reasons"]
    assert b_volume == pytest.approx(volume, abs=1e-6)


# --- 一部だけの壁（2026-11-23 第 82 回）: 壁の長さ・どちらの端から・その端からの空きの答え ----------------------------------
# 長さは端の柱の面から（柱が無い端は通り芯から）。柱の面に届かない端は空いた端（小口は計算が数える）


def test_part_wall_runs_the_answered_length_from_the_column_face_of_the_chosen_end():
    got = _build(WallAnswer("koshi", koshi=0.9, length=1.5, from_end="start"))
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 1.8, -0.1, 0.1, 0.0, 3.0)
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 0.9, "width": 1.5, "height": 2.1}
    assert got["inner"]["length"] == 1.5
    assert got["range"] == {"from": "start", "offset": 0.0, "length": 1.5, "free": ["end"]}
    end = _build(WallAnswer("koshi", koshi=0.9, length=1.0, offset=0.5, from_end="end"))
    assert end["status"] == "build" and end["box"] == Box(2.8, 3.8, -0.1, 0.1, 0.0, 3.0), end
    assert end["range"]["free"] == ["start", "end"]
    # 区間の始めの通りが大きい側（送った順のまま）でも、答えの端の名前の側から測る
    flipped = _build(WallAnswer("koshi", koshi=0.9, length=1.5, from_end="start"),
                     WallSection("x", line=0.0, start=4.6, end=0.0, thickness=0.2))
    assert flipped["box"] == Box(2.8, 4.3, -0.1, 0.1, 0.0, 3.0), flipped
    # 柱の面から柱の面までの長さなら、区間いっぱいの壁と同じ
    whole = _build(WallAnswer("koshi", koshi=0.9, length=4.0, from_end="start"))
    plain = _build(WallAnswer("koshi", koshi=0.9))
    assert (whole["box"], whole["opening"], whole["range"]["free"]) == (plain["box"], plain["opening"], [])


def test_part_wall_ends_free_where_the_end_has_no_column():
    # 終わりの端に柱が無い（吹抜の際の垂壁）。長さの答えが無ければ前のまま聞く。答えがあれば、柱のある端から作る
    cols = [COLS[0]]
    assert _build(WallAnswer("tare", tare=0.6), columns=cols)["code"] == "no_column_face"
    got = _build(WallAnswer("tare", tare=0.6, length=1.85), columns=cols)
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 2.15, -0.1, 0.1, 0.0, 3.0)
    assert got["opening"] == {"offset_x": 0.0, "offset_z": 0.0, "width": 1.85, "height": 2.4}
    assert got["range"] == {"from": "start", "offset": 0.0, "length": 1.85, "free": ["end"]}


def test_part_tare_without_a_floor_below_is_the_hanging_part_from_the_column():
    # 下に床が無い（吹抜）→ 1 枚は no_bottom。垂壁だけで作る（下の開口は FL 0 から 1.85 × 2.4）
    got = _build(WallAnswer("tare", tare=0.6, length=1.85), columns=[COLS[0]], below=())
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 2.15, -0.1, 0.1, 2.4, 3.0)
    assert got["tare_only"]["ends"] == {"start": "column", "end": "free"}
    assert got["tare_only"]["full_code"] == "no_bottom"
    assert got["range"]["free"] == ["end"]


def test_part_wall_offset_is_measured_from_the_grid_where_the_end_has_no_column():
    got = _build(WallAnswer("full", length=1.0, offset=0.5, from_end="start"), columns=[COLS[1]])
    assert got["status"] == "build", got
    assert got["box"] == Box(0.5, 1.5, -0.1, 0.1, 0.0, 3.0)
    assert got["range"]["free"] == ["start", "end"]


@pytest.mark.parametrize("answer, columns, code", [
    (WallAnswer("koshi", koshi=0.9, length=4.5, from_end="start"), COLS, "range_outside"),     # 内法 4.0 を超える
    (WallAnswer("koshi", koshi=0.9, length=1.0, offset=3.5, from_end="end"), COLS, "range_outside"),
    (WallAnswer("koshi", koshi=0.9, length=1.5), COLS, "range_side"),          # 両端に柱 → どちらの端からかを聞く
    (WallAnswer("full", length=1.5), [], "range_side"),                        # どちらにも柱が無い
    (WallAnswer("koshi", koshi=0.9, length=0.0, from_end="start"), COLS, "bad_range"),
    (WallAnswer("koshi", koshi=0.9, length=1.0, offset=-0.1, from_end="start"), COLS, "bad_range"),
])
def test_part_wall_answers_that_do_not_fit_are_asked(answer, columns, code):
    got = _build(answer, columns=columns)
    assert (got["status"], got["code"]) == ("ask", code), got


def test_part_tare_picks_the_column_end_even_when_a_crossing_beam_meets_the_other_end():
    # 柱の無い終わりの端に直交する梁がある（吹抜の際）。どちらの端からを省いた答えは、1 枚の形と同じく柱のある端から測る
    got = _build(WallAnswer("tare", tare=0.2, length=1.85), columns=[COLS[0]], below=(),
                 above=[BEAM, CROSS_BEAMS[1]])
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 2.15, -0.1, 0.1, 2.8, 3.0)
    assert got["range"]["from"] == "start" and got["tare_only"]["ends"]["end"] == "free"


# --- 腰壁の部分だけで作る（2026-11-23 第 88 回・優先表 C5 の ②。上の梁・床板の下端が区間の中で変わる腰壁） ----------------
# 垂壁だけの形（上）の逆。1 枚＋上の開口と同じ数量になる時だけ作る: 型枠 2 × 長さ × 腰壁の高さ（開口の見込は加算しない・
# 壁の上面は A・B のどちらも数えない）。上の開口は一番低い下端から測る（一番小さい開口でも下限を超えれば、どの高さでも引く）
STEP_BEAMS = (Box(0.3, 2.0, -0.2, 0.2, 3.0, 3.6), Box(2.0, 4.3, -0.2, 0.2, 2.6, 3.6))   # 梁の下端 3.0 と 2.6


def test_koshi_under_an_uneven_top_is_built_as_the_low_part_only():
    got = _build(WallAnswer("koshi", koshi=0.9), above=STEP_BEAMS)
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9)
    assert got["wall"] == {"pos_x": 2.3, "pos_y": 0.0, "pos_z": 0.45, "width": 4.0, "depth": 0.2, "height": 0.9}
    assert got["opening"] is None and got["openings_read"] is True
    assert got["inner"] == {"length": 4.0, "height": 0.9, "bottom": 0.0, "top": 0.9}
    # 上の開口は一番低い下端（2.6）から測る: 4.0 × 1.7 = 6.8㎡
    assert got["koshi_only"] == {"opening_above_m": 1.7, "opening_m2": 6.8, "above_bottom": 2.6,
                                 "full_code": "uneven_top"}
    # 腰壁の高さを壁の下端から測る答え（FL が 0.4 上でも、下端 0 から 0.9）
    bottom = _build(WallAnswer("koshi", koshi=0.9, koshi_from="bottom"), above=STEP_BEAMS, floor_level=0.4)
    assert bottom["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9), bottom
    # FL から測る答えは FL から（FL 0.4 → 上端 1.3）
    floor = _build(WallAnswer("koshi", koshi=0.9), above=STEP_BEAMS, floor_level=0.4)
    assert floor["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 1.3), floor


def test_koshi_alone_stands_against_columns_that_stop_below_the_beams():
    # 終わりの端の柱が 2.0 まで（梁の下まで届かない）。腰壁（0〜0.9）は柱が覆うので作る
    got = _build(WallAnswer("koshi", koshi=0.9), columns=[COLS[0], Box(4.3, 4.9, -0.3, 0.3, 0.0, 2.0)],
                 above=STEP_BEAMS)
    assert got["status"] == "build" and got["box"].z1 == 0.9, got
    # 柱が腰壁の上端に届かない → もとの理由で聞き、腰壁だけの理由を添える
    short = _build(WallAnswer("koshi", koshi=0.9), columns=[COLS[0], Box(4.3, 4.9, -0.3, 0.3, 0.0, 0.5)],
                   above=STEP_BEAMS)
    assert (short["status"], short["code"], short["koshi_only"]["code"]) == ("ask", "uneven_top", "short_column")


def test_koshi_with_a_small_opening_above_is_asked_unless_the_project_threshold_is_lower():
    # 腰壁 2.5 → 上の開口 4.0 × 0.1 = 0.4㎡ ≤ 0.5（1 枚＋開口では開口を引かない）
    got = _build(WallAnswer("koshi", koshi=2.5), above=STEP_BEAMS)
    assert (got["status"], got["code"], got["koshi_only"]["code"]) == ("ask", "uneven_top", "small_opening"), got
    assert got["koshi_only"]["opening_m2"] == 0.4
    lower = build_wall_from_answer(X_SECTION, WallAnswer("koshi", koshi=2.5), columns=COLS, below=(SLAB,),
                                   above=STEP_BEAMS, floor_level=0.0, opening_threshold=0.3)
    assert lower["status"] == "build" and lower["box"].z1 == 2.5, lower
    # 腰壁の上端が一番低い下端以上 → 開口が無い
    none = _build(WallAnswer("koshi", koshi=2.7), above=STEP_BEAMS)
    assert none["koshi_only"]["code"] == "no_opening_height"


@pytest.mark.parametrize("kwargs, koshi_code", [
    # 区間の途中に、腰壁の高さに入る梁（下端 0.6）→ 一番低い下端が腰壁の上端より下（開口の高さが無い）
    ({"above": [*STEP_BEAMS, Box(1.0, 1.4, -0.2, 0.2, 0.6, 3.6)]}, "no_opening_height"),
    # FL から測る腰壁で、その階の FL が分からない
    ({"above": STEP_BEAMS, "floor_level": None}, "no_floor_level"),
])
def test_koshi_that_cannot_be_the_low_part_alone_keeps_the_first_question(kwargs, koshi_code):
    got = _build(WallAnswer("koshi", koshi=0.9), **kwargs)
    assert (got["status"], got["code"]) == ("ask", "uneven_top"), got
    assert got["koshi_only"]["code"] == koshi_code, got


def test_only_koshi_answers_fall_back_to_the_low_part_and_the_bottom_still_has_to_be_one_level():
    for answer in (WallAnswer("full"), WallAnswer("koshi_tare", koshi=0.9, tare=0.6)):
        got = _build(answer, above=STEP_BEAMS)
        assert got["code"] == "uneven_top" and "koshi_only" not in got, got
    # 下の天端の段で、高い方の部材が低い天端まで届かない腰壁は前のまま聞く（腰壁の高さが下で決まる）
    floating = (STEP_SLABS[0], Box(2.0, 5.6, -2.0, 2.0, 0.05, 0.15))
    uneven = _build(WallAnswer("koshi", koshi=0.9), below=floating, above=STEP_BEAMS)
    assert uneven["code"] == "uneven_bottom" and "koshi_only" not in uneven
    # 届く段（STEP_SLABS）は、一番低い天端 0 から腰壁の上端 0.9 までの腰壁だけの形で作る（2026-11-23 第 89 回）
    stepped = _build(WallAnswer("koshi", koshi=0.9), below=STEP_SLABS, above=STEP_BEAMS)
    assert stepped["status"] == "build" and stepped["box"] == Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9), stepped
    assert stepped["bottom_steps"]["from"] == 0.0 and stepped["koshi_only"]["full_code"] == "uneven_top"
    # 上が 1 つの高さなら前のまま 1 枚＋開口
    plain = _build(WallAnswer("koshi", koshi=0.9))
    assert plain["opening"] is not None and "koshi_only" not in plain


async def _calculated(db, test_organization, test_user, name, members):
    project = Project(id=uuid4(), name=name, organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    made = []
    for label, mtype, box_, opening in members:
        member = _member(floor, label, mtype, box_)
        db.add(member)
        made.append((label, member, opening))
    await db.flush()
    for _label, member, opening in made:
        if opening:
            db.add(Opening(id=uuid4(), member_id=member.id, type="AW", name="答えの開口", shape="rect",
                           area=round(opening["width"] * opening["height"], 6), **opening))
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    result = await EstimationService.calculate_project(db, project.id)
    rows = {r["member_id"]: r for r in result["results"]}
    out = {}
    for label, member, _opening in made:
        row = rows[str(member.id)]
        assert row["has_error"] is False, (label, row["reasons"])
        out[label] = (row["net_area"], round(areas.get(member.id, 0.0), 6), row["concrete_volume"])
    return out


async def test_low_part_alone_calculates_like_the_wall_with_the_opening_for_every_member(
    async_db_session, test_organization, test_user,
):
    """上の梁が 1 つの高さの形で、1 枚＋上の開口（腰壁 0.9）と、腰壁だけの箱（0〜0.9）を A・B で計算し、壁だけでなく
    柱・床板・梁の数量も全部同じになる（梁の底・柱の面の接続を、開口の空きを除いて測る）。壁は手計算とも合わせる"""
    plain = _build(WallAnswer("koshi", koshi=0.9))
    assert plain["status"] == "build" and plain["opening"] is not None, plain
    frame = [(f"C{i}", "COL", c, None) for i, c in enumerate(COLS)] + [("S", "SLB", SLAB, None), ("G", "GIR", BEAM, None)]
    whole = await _calculated(async_db_session, test_organization, test_user, "腰壁 1 枚＋開口",
                              frame + [("W", "WAL", plain["box"], plain["opening"])])
    alone = await _calculated(async_db_session, test_organization, test_user, "腰壁だけ",
                              frame + [("W", "WAL", Box(0.3, 4.3, -0.1, 0.1, 0.0, 0.9), None)])
    assert alone == whole
    form, volume = 2 * 4.0 * 0.9, 0.2 * 4.0 * 0.9
    assert alone["W"] == (pytest.approx(round(form, 2)), pytest.approx(form, abs=1e-6),
                          pytest.approx(round(volume, 3)))


# --- 下の天端の段（2026-11-23 第 89 回・優先表 C5 の ② 地上の壁の残り・計画 §28）---------------------------------------
# 岐阜の腰壁の答えで、壁の下の床板の天端が FL と FL−10 で区間の中で分かれ「下が変わる」で聞いていた（5 区間）。
# 段の上の部材（床板・梁・基礎梁・基礎）は躯体の区分の順序で壁より先の部分なので、壁を一番低い天端から立てて重ねても
# 重なりは壁から引かれ、側面は段どおりに測られる。段の上の部材が一番低い天端まで届く（壁の下に空きが残らない）時だけ。
# 独立期待値: 柱の面 0.3〜4.3。床板 S1 の天端 0（0.3〜2.0 の 1.7m）・床板 S2 の天端 −0.01（2.0〜4.3 の 2.3m）。
STEP_COLS = [Box(-0.3, 0.3, -0.3, 0.3, -0.2, 3.6), Box(4.3, 4.9, -0.3, 0.3, -0.2, 3.6)]
STEP_S1 = Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0)
STEP_S2 = Box(2.0, 5.6, -2.0, 2.0, -0.2, -0.01)


@pytest.mark.parametrize("answer, opening", [
    # 腰壁 0.9（FL 0 から）: 壁の下端 −0.01 から 0.91 の所に開口（高さ 3.0 − 0.9 = 2.1）
    (WallAnswer("koshi", koshi=0.9), {"offset_x": 0.0, "offset_z": 0.91, "width": 4.0, "height": 2.1}),
    (WallAnswer("koshi_tare", koshi=0.9, tare=0.6), {"offset_x": 0.0, "offset_z": 0.91, "width": 4.0, "height": 1.5}),
    (WallAnswer("full"), None),
])
def test_stepped_bottom_builds_one_wall_from_the_lowest_top(answer, opening):
    got = _build(answer, columns=STEP_COLS, below=(STEP_S1, STEP_S2))
    assert got["status"] == "build", got
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, -0.01, 3.0)
    assert got["inner"] == {"length": 4.0, "height": 3.01, "bottom": -0.01, "top": 3.0}
    assert got["opening"] == opening
    # 段の高さごとの割合（近い順＝高い方から）を根拠に残す
    assert got["bottom_steps"] == {"from": -0.01, "levels": [{"z": 0.0, "share": 0.425}, {"z": -0.01, "share": 0.575}]}


@pytest.mark.parametrize("kwargs, answer, why", [
    # 高い方の床板の下端が低い天端より上（壁の下の 2.0〜4.3 でなく 0.3〜2.0 に空きが残る）
    ({"below": (Box(-1.0, 2.0, -2.0, 2.0, 0.005, 0.15), STEP_S2)}, WallAnswer("full"), "高い方が −0.01 まで届かない"),
    # 低い方の部材が区間の一部だけで、残りは何も無い
    ({"below": (Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(3.0, 5.6, -2.0, 2.0, -0.2, -0.01))}, WallAnswer("full"),
     "2.0〜3.0 に何も無い"),
    # 低い方の床板の真下に隠れた基礎（天端 −0.5）の天端までは下りない（見える面は 0 と −0.01）。高い方の床板は
    # −0.01 までしか届かないので空きが残るとみなさず、見える一番低い天端 −0.01 から立てる → この形は作る（下の試験）
    # 腰壁を壁の下端から測る答え（どちらの天端から測るかが決まらない）
    ({}, WallAnswer("koshi", koshi=0.9, koshi_from="bottom"), "壁の下端から"),
])
def test_stepped_bottom_that_leaves_a_void_or_an_unclear_datum_is_still_asked(kwargs, answer, why):
    args = {"columns": STEP_COLS, "below": (STEP_S1, STEP_S2), **kwargs}
    got = _build(answer, **args)
    assert got["status"] == "ask" and got["code"] == "uneven_bottom", why
    assert "bottom_steps" not in got


def test_stepped_bottom_is_not_used_for_a_hanging_wall():
    # 垂壁は下の天端が数量に効かないので、段の上に 1 枚＋開口を立てず、垂壁だけの形で作る（開口の中に重なりを作らない）
    got = _build(WallAnswer("tare", tare=0.6), columns=STEP_COLS, below=(STEP_S1, STEP_S2))
    assert got["status"] == "build", got
    assert "bottom_steps" not in got and got["tare_only"]["full_code"] == "uneven_bottom"
    assert got["box"] == Box(0.3, 4.3, -0.1, 0.1, 2.4, 3.0)


async def test_stepped_bottom_wall_is_measured_along_the_steps(async_db_session, test_organization, test_user):
    """一番低い天端から立てた腰壁を全計算に通す。形の計算 B（採用値）は、先の部分の床板 S1 との重なりを引いて側面を
    段どおりに測る（手計算: 片面 1.7×0.9 + 2.3×0.91 = 3.623・両面 7.246）。体積も段どおり（0.2×3.623）で計算の誤りにならない。
    積算式 A は箱の高さで測るので、重なりの側面 2×1.7×0.01 = 0.034 だけ多い（A の壁の式の限り・参考の値）"""
    got = _build(WallAnswer("koshi", koshi=0.9), columns=STEP_COLS, below=(STEP_S1, STEP_S2))
    assert got["status"] == "build", got
    frame = [(f"C{i}", "COL", c, None) for i, c in enumerate(STEP_COLS)] + [
        ("S1", "SLB", STEP_S1, None), ("S2", "SLB", STEP_S2, None), ("G", "GIR", BEAM, None)]
    out = await _calculated(async_db_session, test_organization, test_user, "段の上の腰壁",
                            frame + [("W", "WAL", got["box"], got["opening"])])
    a, b, volume = out["W"]
    side = 1.7 * 0.9 + 2.3 * 0.91
    assert b == pytest.approx(round(2 * side, 2))
    assert volume == pytest.approx(round(0.2 * side, 3))
    assert a == pytest.approx(round(2 * side + 2 * 1.7 * 0.01, 2))


def test_stepped_bottom_starts_at_the_lowest_visible_top_not_a_hidden_member():
    # 低い方の床板 S2 の真下に基礎（天端 −0.5）が隠れている。壁は見える一番低い天端 −0.01 から立てる
    footing = Box(2.5, 4.0, -1.0, 1.0, -1.0, -0.5)
    got = _build(WallAnswer("full"), columns=STEP_COLS, below=(STEP_S1, STEP_S2, footing))
    assert got["status"] == "build", got
    assert got["bottom_steps"]["from"] == -0.01 and got["inner"]["bottom"] == -0.01
