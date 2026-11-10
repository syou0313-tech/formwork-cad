"""立体の座標を 0.5mm 格子の 10 進の値へ揃える（2026-11-11）。

押し出しの上端は「高さ + 下端」の 2 進の足し算で、梁（高さ 0.7・下端 -0.6）の上端が
0.09999999999999998、床板（高さ 0.15・下端 -0.05）の上端が 0.1 になっていた。梁で切った床板に
厚さ 1e-17m の帯が残り、その下面が床板の底面（1 か所 1.0㎡ 以下なので引かれない）として数えられた。
generated_solid_sql は小数 4 桁の文字列を経由して座標を 10 進の値に最も近い 2 進の値へ揃える
（PostGIS 3.5 の ST_SnapToGrid は POLYHEDRALSURFACE を扱えない）。減算の結果は丸めない。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _project(db, organization, user, elevation=0.0):
    project = Project(id=uuid4(), name="座標の格子", organization_id=organization.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=elevation)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _member(floor, kind, width, depth, height, x, y, z, name):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=width, depth=depth,
                  height=height, pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


async def test_beam_and_slab_tops_match_and_no_sliver_is_counted_as_slab_bottom(
    async_db_session, test_organization, test_user,
):
    """床板 S（x 0..4, y 0..3, z -0.05..0.1）の中に大梁 G（x 0.5..3.5, y 1.35..1.65, z -0.6..0.1）。

    梁は床板より先なので床板を切る。床板の底面 = 4×3 − 3×0.3 = 11.1（修正前は梁の上に残った
    薄い帯の下面 3×0.3=0.9 が 1.0㎡ 以下として残り 12.0）。
    梁 = 底 0.9 + 両側 (3×0.7 − 床板の帯 3×0.15)×2 + 両端 (0.3×0.7 − 床板 0.3×0.15)×2 = 4.53
    床板の体積 = 4×3×0.15 − 3×0.3×0.15 = 1.665
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    slab = _member(floor, "SLB", 4, 3, .15, 2, 1.5, .025, "S")
    beam = _member(floor, "GIR", 3, .3, .7, 2, 1.5, -.25, "G")
    db.add_all([slab, beam])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    tops = (await db.execute(text("""
        SELECT (SELECT ST_ZMax(solid_geometry) FROM members WHERE id=:beam),
               (SELECT ST_ZMax(solid_geometry) FROM members WHERE id=:slab),
               (SELECT ST_ZMax(solid_geometry) FROM members WHERE id=:beam)
                 = (SELECT ST_ZMax(solid_geometry) FROM members WHERE id=:slab)
    """), {"beam": beam.id, "slab": slab.id})).one()
    assert tops[2] is True and tops[0] == 0.1 and tops[1] == 0.1, tops
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    assert areas[slab.id] == pytest.approx(11.1)
    assert breakdown[str(slab.id)]["bottom_formwork"]["net_area_m2"] == pytest.approx(11.1)
    assert areas[beam.id] == pytest.approx(4.53)
    volume = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                               {"id": slab.id})).scalar_one()
    assert volume == pytest.approx(1.665)


async def test_solid_coordinates_are_the_nearest_binary_values_of_the_decimal_grid(
    async_db_session, test_organization, test_user,
):
    """全件の生成と部材単体の再生成が同じ立体（EWKB が一致）を作り、座標は 10 進 4 桁の値そのもの。

    x の西端 -199.9945 は 2D の 0.5mm 格子（k×0.0005 の 2 進の掛け算）では -199.99450000000002 になる値。
    上端 0.35 + 2.45（下端 2.45・高さ 0.35 → 2.8）も 2 進の足し算で 2.8 からずれる値。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, elevation=2.45)
    beam = _member(floor, "GIR", .3, 5, .35, -199.8445, 3, .175, "far")
    db.add(beam)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    batch = (await db.execute(text("SELECT ST_AsEWKB(solid_geometry) FROM members WHERE id=:id"),
                              {"id": beam.id})).scalar_one()
    await db.execute(text("UPDATE members SET solid_geometry=NULL WHERE id=:id"), {"id": beam.id})
    await db.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {"mid": str(beam.id)})
    await db.commit()
    row = (await db.execute(text("""
        SELECT ST_AsEWKB(solid_geometry) AS ewkb, ST_XMin(solid_geometry) AS xmin,
               ST_ZMin(solid_geometry) AS zmin, ST_ZMax(solid_geometry) AS zmax,
               (SELECT bool_and(ST_X(p.geom) = round(ST_X(p.geom)::numeric, 4)::float8
                            AND ST_Y(p.geom) = round(ST_Y(p.geom)::numeric, 4)::float8
                            AND ST_Z(p.geom) = round(ST_Z(p.geom)::numeric, 4)::float8)
                  FROM ST_DumpPoints(solid_geometry) p) AS decimal_grid,
               ST_NumGeometries(solid_geometry) AS faces, ST_Volume(solid_geometry) AS volume
        FROM members WHERE id=:id
    """), {"id": beam.id})).one()
    assert bytes(row.ewkb) == bytes(batch)
    assert row.xmin == -199.9945 and row.zmin == 2.45 and row.zmax == 2.8
    assert row.decimal_grid is True
    assert row.faces == 6
    assert row.volume == pytest.approx(.3 * 5 * .35)


async def test_door_bottom_is_the_same_binary_value_as_the_wall_bottom(
    async_db_session, test_organization, test_user,
):
    """開口の立体（opening_service が小数 6 桁で書く）の下端と壁の下端 2.8 が 2 進で一致する。

    k×0.0005 の 2 進の掛け算で揃えると 2.8 は 2.8000000000000003 になり、戸の下に厚さ 1 単位の
    帯が残る。壁 x -2..2, y -0.1..0.1, z 2.8..5.8、戸 0.9×2.0（下端は壁の下端）。
    壁 = 両面 (4×3 − 1.8)×2 + 両端 0.2×3×2 = 21.6（戸は 0.5㎡ 超で控除。見込は拾わない）
    体積 = 4×0.2×3 − 0.9×2.0×0.2 = 2.04
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, elevation=2.8)
    wall = _member(floor, "WAL", 4, .2, 3, 0, 0, 1.5, "W")
    db.add(wall)
    await db.flush()
    db.add(Opening(id=uuid4(), member_id=wall.id, type="WD", name="D-1", shape="rect",
                   width=.9, height=2.0, offset_x=1.0, offset_z=0, area=1.8))
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await OpeningProcessingService.ensure_wkt_for_project(db, project.id)
    bottoms = (await db.execute(text("""
        SELECT ST_ZMin(o.geometry) = ST_ZMin(m.solid_geometry), ST_ZMin(m.solid_geometry)
        FROM openings o JOIN members m ON m.id=o.member_id WHERE m.id=:id
    """), {"id": wall.id})).one()
    assert bottoms[0] is True and bottoms[1] == 2.8
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    assert areas[wall.id] == pytest.approx(21.6)
    volume = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                               {"id": wall.id})).scalar_one()
    assert volume == pytest.approx(2.04)
