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
from src.services.wall_answer_build import Box, WallAnswer, WallSection, build_wall_from_answer

# 通り 0 と 4.6 に 0.6 角の柱（面は 0.3 と 4.3 → 内法の長さ 4.0）。床板の天端 0・梁の下端 3.0（内法の高さ 3.0）
COLS = [Box(-0.3, 0.3, -0.3, 0.3, 0.0, 3.6), Box(4.3, 4.9, -0.3, 0.3, 0.0, 3.6)]
SLAB = Box(-1.0, 5.6, -2.0, 2.0, -0.2, 0.0)
BEAM = Box(0.3, 4.3, -0.2, 0.2, 3.0, 3.6)
X_SECTION = WallSection("x", line=0.0, start=0.0, end=4.6, thickness=0.2)


def _build(answer, section=X_SECTION, columns=COLS, below=(SLAB,), above=(BEAM,), walls=()):
    return build_wall_from_answer(section, answer, columns=columns, below=below, above=above, walls=walls)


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
    # 床の天端が区間の中で変わる（段差）
    ({"below": (Box(-1.0, 2.0, -2.0, 2.0, -0.2, 0.0), Box(2.0, 5.6, -2.0, 2.0, -0.2, 0.15))}, "uneven_bottom"),
    # 端の柱が梁の下端まで無い
    ({"columns": [COLS[0], Box(4.3, 4.9, -0.3, 0.3, 0.0, 2.5)]}, "short_column"),
    # 既にある壁と重なる（再回答で作り直す時は、呼ぶ側が自分の壁を外して渡す）
    ({"walls": (Box(1.0, 2.0, -0.1, 0.1, 0.0, 3.0),)}, "existing_wall"),
])
def test_sections_that_are_not_one_inner_box_are_asked_not_built(kwargs, code):
    got = _build(WallAnswer("koshi", koshi=0.9), **kwargs)
    assert got["status"] == "ask", got
    assert got["code"] == code, got
    assert got["reason"]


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


@pytest.mark.parametrize("answer, form, volume", [
    # 手計算: 型枠 = 2 ×（4.0 × 3.0 − 開口）・体積 = 0.2 ×（4.0 × 3.0 − 開口）
    (WallAnswer("koshi", koshi=0.9), 2 * (12.0 - 4.0 * 2.1), 0.2 * (12.0 - 4.0 * 2.1)),
    (WallAnswer("tare", tare=0.6), 2 * (12.0 - 4.0 * 2.4), 0.2 * (12.0 - 4.0 * 2.4)),
    (WallAnswer("koshi_tare", koshi=0.9, tare=0.6), 2 * (12.0 - 4.0 * 1.5), 0.2 * (12.0 - 4.0 * 1.5)),
    (WallAnswer("full"), 2 * 12.0, 0.2 * 12.0),
])
async def test_built_wall_and_opening_calculate_without_overlap_errors(
    answer, form, volume, async_db_session, test_organization, test_user,
):
    db = async_db_session
    project = Project(id=uuid4(), name=f"答えの壁 {answer.kind}", organization_id=test_organization.id,
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    db.add_all([_member(floor, f"C{i}", "COL", c) for i, c in enumerate(COLS)]
               + [_member(floor, "S1", "SLB", SLAB), _member(floor, "G1", "GIR", BEAM)])
    got = _build(answer)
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
