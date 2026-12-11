"""壁の開口の空きは接続部ではない（基準 第4編第2章第2節 1(2)2)・2026-11-19・計画 A-3 の (a)）。

岐阜の作った壁の照合（docs/verification/completion-condition-1/handcalc_opening_shapes.py の形 8・9）で、
腰壁の上の大梁・床板の底面が、開口で空いて接していない腰壁の箱の天端（1.0㎡ 超）を接続として引いていた。
期待値は寸法からの手計算（製品のコードを使わない）:
  梁 5.2×0.4×0.8（下端 3.0）: 底 2.08＋側 2×5.2×0.8＝8.32＋空いた両端 2×0.4×0.8＝0.64 ＝ 11.04
  壁 4×0.3×3（下端 0）の天端 4×0.3＝1.2㎡ ＞ 1.0 → 腰壁（開口が天端まで）なら引かない、垂壁が残れば引く。
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from shapely.geometry import box as rect

from src.db.models import Floor, Member, Opening, Project
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import EstimationService as E, opening_voids_scope
from src.services.opening_voids import large_opening_voids, void_rectangle, without_voids
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def member(kind, w, d, h, x=0.0, y=0.0, z=0.0):
    return SimpleNamespace(id=uuid4(), name=kind, type=kind, width=w, depth=d, height=h,
                           pos_x=x, pos_y=y, pos_z=z, bottom_face_policy=None, properties={})


def beam_a(beam, *adjacent):
    return E._calc_beam(beam, beam.width, beam.height, beam.depth, list(adjacent))


# 壁の中心からの相対の空き。壁 4×0.3×3（中心の高さ 1.5）の全幅の開口: 腰壁は offset_z 1・高さ 2（天端まで）、
# 垂壁は offset_z 0・高さ 2.5（上 0.5 が残る）。厚さの向きは製品の開口の立体と同じく壁厚＋1.0 の幅
SILL = (-2.0, 2.0, -0.65, 0.65, -0.5, 1.5)
SOFFIT = (-2.0, 2.0, -0.65, 0.65, -1.5, 1.0)


@pytest.mark.parametrize("voids,expected", [((), 9.84), ((SILL,), 11.04), ((SOFFIT,), 9.84)],
                         ids=["no-opening", "sill-wall", "soffit-wall"])
def test_formula_a_beam_bottom_over_a_sill_wall_is_not_a_connection(voids, expected):
    girder = member("GIR", 5.2, .4, .8, z=3.4)
    wall = member("WAL", 4, .3, 3, z=1.5)
    with opening_voids_scope({str(wall.id): list(voids)}):
        result = beam_a(girder, wall)
    assert result.net_area == pytest.approx(expected)
    assert result.bottom_formwork["net_area_m2"] == pytest.approx(2.08 if voids == (SILL,) else 0.88)


def test_formula_a_beam_along_y_keeps_the_bottom_in_its_own_coordinates():
    girder = member("GIR", .4, 5.2, .8, z=3.4)
    wall = member("WAL", .3, 4, 3, z=1.5)
    with opening_voids_scope({str(wall.id): [(-.65, .65, -2.0, 2.0, -.5, 1.5)]}):
        assert beam_a(girder, wall).net_area == pytest.approx(11.04)


@pytest.mark.parametrize("void_x,expected", [((-3.0, -2.0), 13.44 - 1.5), ((-3.0, 0.0), 13.44)],
                         ids=["rest-1.5m2-deducted", "rest-0.9m2-kept"])
def test_formula_a_partial_opening_leaves_the_rest_to_the_one_m2_rule(void_x, expected):
    # 梁 6.4×0.4×0.8: 底 2.56＋側 10.24＋両端 0.64 ＝ 13.44。壁 6 の天端のうち空きの外が 5×0.3＝1.5（＞1.0）/ 3×0.3＝0.9
    girder = member("GIR", 6.4, .4, .8, z=3.4)
    wall = member("WAL", 6, .3, 3, z=1.5)
    with opening_voids_scope({str(wall.id): [(*void_x, -.65, .65, -.5, 1.5)]}):
        assert beam_a(girder, wall).net_area == pytest.approx(expected)


def test_formula_a_slab_bottom_and_column_face_skip_the_void():
    slab = member("SLB", 6, 6, .15, z=3.075)
    wall = member("WAL", 4, .3, 3, z=1.5)
    with opening_voids_scope({str(wall.id): [SILL]}):
        assert E._calc_slab(slab, 6, .15, 6, [], adjacent=[wall]).net_area == pytest.approx(36.0)
    assert E._calc_slab(slab, 6, .15, 6, [], adjacent=[wall]).net_area == pytest.approx(34.8)
    # 柱 1 角・高さ 3 の面に壁 4×0.4 の端（0.4×3＝1.2）が接する。開口が柱の面から 1.0 の幅で全高なら接していない
    column = member("COL", 1, 1, 3, z=1.5)
    side_wall = member("WAL", 4, .4, 3, x=2.5, z=1.5)
    with opening_voids_scope({str(side_wall.id): [(-2.0, -1.0, -.7, .7, -1.5, 1.5)]}):
        assert E._calc_column(column, 1, 3, 1, [side_wall]).net_area == pytest.approx(12.0)
    assert E._calc_column(column, 1, 3, 1, [side_wall]).net_area == pytest.approx(10.8)


def _opening_row(width, height, *, shape="rect", aligned=True):
    return SimpleNamespace(member_id="w", width=width, height=height, area=None, shape=shape,
                           x0=0, x1=width, y0=-.5, y1=.5, z0=0, z1=height,
                           pos_x=0, pos_y=0, center_z=1.5, axis_aligned=aligned)


@pytest.mark.parametrize("row,kept", [
    (_opening_row(1.0, .5), False),          # 0.5㎡ ちょうどは引かない＝壁がある
    (_opening_row(1.0, .51), True),
    (_opening_row(1.0, .49), False),
    (_opening_row(1.0, 2.0, shape="circle"), False),
    (_opening_row(1.0, 2.0, aligned=False), False),
], ids=["0.50", "0.51", "0.49", "circle", "not-axis-aligned"])
def test_only_openings_over_the_threshold_are_voids(row, kept):
    assert bool(large_opening_voids([row], .5)) is kept


def test_void_must_reach_the_face_plane():
    void = (0, 1, -.5, .5, 1.0, 3.0)
    assert void_rectangle("z", 3.0, void).equals(rect(0, -.5, 1, .5))
    assert void_rectangle("z", 3.01, void) is None
    rest, removed = without_voids(rect(-2, -.15, 2, .15), "z", 3.0, [void])
    assert removed == pytest.approx(.3) and rest.area == pytest.approx(.9)


# ---- 形の計算 B（試験用 DB・HTTP を通さない計算の層）----

@pytest.fixture
async def frame_project(async_db_session, test_organization):
    project = Project(id=uuid4(), name="Synthetic wall opening contacts", organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    async_db_session.add_all([project, floor])
    await async_db_session.flush()
    return project, floor


def _db_member(floor, kind, width, depth, height, x, y, z):
    return Member(id=uuid4(), floor_id=floor.id, name=f"{kind}-{uuid4().hex[:6]}", type=kind,
                  width=width, depth=depth, height=height, pos_x=x, pos_y=y, pos_z=z)


async def _breakdown(db, project, members, wall, openings):
    db.add_all(members)
    await db.flush()
    for offset_x, offset_z, width, height in openings:
        db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name="synthetic", width=width, height=height,
                       area=width * height, offset_x=offset_x, offset_z=offset_z,
                       is_deducted=width * height > .5))
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)


@pytest.mark.parametrize("openings,bottom", [([], .88), ([(0, 1, 4, 2)], 2.08), ([(0, 0, 4, 2.5)], .88)],
                         ids=["no-opening", "sill-wall", "soffit-wall"])
async def test_formula_b_beam_bottom_over_a_sill_wall_is_not_a_connection(
    async_db_session, frame_project, openings, bottom,
):
    project, floor = frame_project
    girder = _db_member(floor, "GIR", 5.2, .4, .8, 0, 0, 3.4)
    wall = _db_member(floor, "WAL", 4, .3, 3, 0, 0, 1.5)
    _areas, breakdown = await _breakdown(async_db_session, project, [girder, wall], wall, openings)
    bd = breakdown[str(girder.id)]
    assert bd["bottom_formwork"]["net_area_m2"] == pytest.approx(bottom)
    voided = [c for c in bd["contacts"] if c.get("opening_void_area")]
    assert [c["opening_void_area"] for c in voided] == ([1.2] if bottom == 2.08 else [])


async def test_formula_b_partial_opening_leaves_the_rest_to_the_one_m2_rule(async_db_session, frame_project):
    project, floor = frame_project
    girder = _db_member(floor, "GIR", 6.4, .4, .8, 0, 0, 3.4)
    wall = _db_member(floor, "WAL", 6, .3, 3, 0, 0, 1.5)
    _areas, breakdown = await _breakdown(async_db_session, project, [girder, wall], wall, [(0, 1, 1, 2)])
    # 天端 6×0.3 のうち空きの外 5×0.3＝1.5（＞1.0）を引く。底 2.56 − 1.5 ＝ 1.06
    assert breakdown[str(girder.id)]["bottom_formwork"]["net_area_m2"] == pytest.approx(1.06)


async def test_formula_b_slab_bottom_over_a_sill_wall_keeps_the_whole_bottom(async_db_session, frame_project):
    project, floor = frame_project
    slab = _db_member(floor, "SLB", 6, 6, .15, 0, 0, 3.075)
    wall = _db_member(floor, "WAL", 4, .3, 3, 0, 0, 1.5)
    areas, _breakdown_ = await _breakdown(async_db_session, project, [slab, wall], wall, [(0, 1, 4, 2)])
    assert areas[slab.id] == pytest.approx(36.0)


# ---- 差し込みの切り欠きと開口の空き（2026-11-23 第 87 回・岐阜 4 階 壁 XA9 YA3-YA2 の手計算との不一致 +0.52㎡）----
# 壁 a（X の向き・先）の端が壁 b（Y の向き・後）へ 0.161m 差し込む（T の取り合い・v18）。開口は長さいっぱい
# 7.3×2.85（下端から 0.66）。b の切り欠き（a に切られた面）は 1.0㎡ 以下なら面に戻すが、戻すのは a が本当に b の面を
# 切った所だけ。a・b どちらかの開口の空きの高さでは、a は面を切っていない（a が無いか、b の面が無い）。
# 期待値は寸法からの手計算（製品のコードを使わない・handcalc_general.py の notch と同じ読み）:
#   空きの外の切り欠き 0.18×(0.66＋0.45)＝0.1998㎡（a の高さ 3.96 のうち開口の 2.85 を除く）。空きが無ければ 0.18×3.96＝0.7128。
#   b の開口あり: 側 2×(7.3×4.21 − 20.805)＝19.856＋端 2×(0.18×4.21 − 0.18×2.85)＝0.4896 ＝ 20.3456（切り欠きは戻すので引かない）
#   b の開口なし: 側 2×7.3×4.21＝61.466＋端 2×0.18×4.21＝1.5156 ＝ 62.9816
FULL_OPENING = (0, .66, 7.3, 2.85)


@pytest.mark.parametrize("a_open,b_open,b_area,notch", [
    (False, False, 62.98, .713),
    (True, True, 20.35, .2),
    (True, False, 62.98, .2),
    (False, True, 20.35, .2),
], ids=["no-openings", "both-open", "inserting-wall-open", "notched-wall-open"])
async def test_formula_b_insertion_notch_leaves_out_the_opening_voids(
    async_db_session, frame_project, a_open, b_open, b_area, notch,
):
    areas, b, notches = await _insertion_walls(async_db_session, frame_project, a_open, b_open)
    assert [c["contact_area"] for c in notches] == [pytest.approx(notch)]
    assert not notches[0]["deducted"]
    assert areas[b.id] == pytest.approx(b_area, abs=.005)


@pytest.mark.parametrize("calculate", [Spatial.calculate_net_geometries_batch, Spatial.calculate_net_geometries_optimized])
async def test_formula_b_inserting_wall_opening_leaves_the_notched_wall_whole(async_db_session, frame_project, calculate):
    areas, b, _notches = await _insertion_walls(async_db_session, frame_project, True, False, calculate)
    assert areas[b.id] == pytest.approx(62.98, abs=.005)
    result = await async_db_session.execute(text("""
        SELECT ST_Volume(m.net_geometry), (r.input_values->>'remaining_volume_before_openings_m3')::float
        FROM members m JOIN calculation_reasons r ON r.member_id=m.id
        WHERE m.id=:member AND r.calculation_type='geometry_volume_before_openings'
    """), {"member": b.id})
    net, recorded = result.one()
    expected = 7.3 * .18 * 4.21 - .161 * .18 * (3.96 - 2.85)
    assert net == pytest.approx(expected, abs=1e-8)
    assert recorded == pytest.approx(expected, abs=1e-8)


async def test_opening_below_project_threshold_keeps_the_full_priority_cut(async_db_session, frame_project):
    project, _floor = frame_project
    project.settings = {"small_opening_threshold_m2": 21}
    _, b, _ = await _insertion_walls(async_db_session, frame_project, True, False)
    net = await async_db_session.scalar(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"), {"id": b.id})
    assert net == pytest.approx(7.3 * .18 * 4.21 - .161 * .18 * 3.96)


async def _insertion_walls(async_db_session, frame_project, a_open, b_open, calculate=Spatial.calculate_net_geometries_batch):
    project, floor = frame_project
    b = _db_member(floor, "WAL", .18, 7.3, 4.21, 0, 0, 2.105)
    a = _db_member(floor, "WAL", 7.3, .18, 3.96, .071 - 3.65, -3.557, 1.98)
    db = async_db_session
    db.add_all([a, b])
    await db.flush()
    for wall, is_open in ((a, a_open), (b, b_open)):
        if is_open:
            offset_x, offset_z, width, height = FULL_OPENING
            db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name="synthetic", width=width, height=height,
                           area=width * height, offset_x=offset_x, offset_z=offset_z, is_deducted=True))
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await calculate(db, project.id)
    areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    notches = [c for c in breakdown[str(b.id)]["contacts"] if c.get("deduction_rule") == "mlit_insertion_notch"]
    return areas, b, notches
