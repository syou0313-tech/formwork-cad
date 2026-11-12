"""接続を見る押し出し（0.25mm）の試験（2026-11-12・計画の追記 7 の確認 H）。

固定する仕様:
- 立体の座標は 0.5mm の格子にそろえてある（spatial_queries.generated_solid_sql）。部材が接しているかは、面を外へ
  CONTACT_PROBE_M（0.25mm＝格子の半分）押し出した所が相手の箱の中にあるかで見る。ぴったり接する面（0）と、
  0.5mm の重なり・すき間を取り違えない
- 相手が面を 0.5mm 越えて重なる時も接続。2026-11-12 まで押し出しが 1mm で、0.5mm の重なりを接続として拾わず、
  重なった相手の薄い部分の面と同じ位置の型枠を 2 回数えていた（岐阜薬科大学の照合で 5 部材）
- 積算式 A（estimation_service._side_contacts・_bottom_contact）と幾何 B（fast_contact_area・safe_contact_area・
  壁の接触の帯）が同じ値を使う

期待値は矩形の独立の手計算（製品のコードを使わない）:
  梁 GIR 2.0(x)×0.3(y)×0.6(z)、中心 (1, 0, 0.3) → x 0..2 / y -0.15..0.15 / z 0..0.6
    底 2×0.3=0.6、側面 2×0.6=1.2 が 2 面、空いた端 0.3×0.6=0.18 が 2 面 → 計 3.36
  壁 WAL（あとの部分）2.0×0.3×0.6 を y だけずらして置く:
    中心 y 0.0005 → y -0.1495..0.1505（梁の +y の面を 0.5mm 越えて重なる）→ 接続 2×0.6=1.2 > 1.0 で引く → 2.16
    中心 y 0.3    → y 0.15..0.45（ぴったり接する）→ 同じく 2.16
    中心 y 0.3005 → y 0.1505..0.4505（0.5mm のすき間）→ 接続なし → 3.36
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CONTACT_PROBE_M
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import _bottom_contact, _side_contacts
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

BEAM = (0.0, 2.0, -0.15, 0.15, 0.0, 0.6)
OVERLAP = (0.0, 2.0, -0.1495, 0.1505, 0.0, 0.6)
TOUCHING = (0.0, 2.0, 0.15, 0.45, 0.0, 0.6)
GAP = (0.0, 2.0, 0.1505, 0.4505, 0.0, 0.6)


def test_probe_is_half_of_the_coordinate_grid():
    """押し出しは座標の格子 0.5mm の半分。0 と 0.5mm の間にあるので、どちらとも取り違えない"""
    assert CONTACT_PROBE_M == pytest.approx(0.0005 / 2)


class TestFormulaA:
    def test_side_contact_sees_half_millimetre_overlap(self):
        assert ("Y", "+") in _side_contacts(BEAM, OVERLAP)

    def test_side_contact_sees_touching_face(self):
        assert ("Y", "+") in _side_contacts(BEAM, TOUCHING)

    def test_side_contact_ignores_half_millimetre_gap(self):
        assert ("Y", "+") not in _side_contacts(BEAM, GAP)

    def test_bottom_contact_sees_overlap_and_ignores_gap(self):
        below_overlap = (0.0, 2.0, -0.15, 0.15, -1.0, 0.0005)   # 下の部材が底を 0.5mm 越えて重なる
        below_gap = (0.0, 2.0, -0.15, 0.15, -1.0, -0.0005)      # 0.5mm のすき間
        assert _bottom_contact(BEAM, below_overlap) is not None
        assert _bottom_contact(BEAM, below_gap) is None


@pytest.fixture
async def probe_project(async_db_session, test_organization):
    project = Project(id=uuid4(), name="接続を見る押し出しの試験", organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    async_db_session.add_all([project, floor])
    await async_db_session.flush()
    return project, floor


async def _calculate(db, project, members):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)


@pytest.mark.parametrize("wall_y,expected,deducted", [
    (0.0005, 2.16, True),   # 梁の面を 0.5mm 越えて重なる（2026-11-12 まで 3.36）
    (0.3, 2.16, True),      # ぴったり接する（前と同じ）
    (0.3005, 3.36, False),  # 0.5mm のすき間
], ids=["overlap_half_mm", "touching", "gap_half_mm"])
async def test_geometry_b_beam_face_and_wall(async_db_session, probe_project, wall_y, expected, deducted):
    project, floor = probe_project
    beam = Member(id=uuid4(), floor_id=floor.id, name="G1", type="GIR",
                  width=2.0, depth=0.3, height=0.6, pos_x=1.0, pos_y=0.0, pos_z=0.3)
    wall = Member(id=uuid4(), floor_id=floor.id, name="W1", type="WAL",
                  width=2.0, depth=0.3, height=0.6, pos_x=1.0, pos_y=wall_y, pos_z=0.3)
    areas, breakdown = await _calculate(async_db_session, project, [beam, wall])
    assert areas[beam.id] == pytest.approx(expected)
    contacts = [c for c in breakdown[str(beam.id)]["contacts"] if c["other_id"] == str(wall.id)]
    assert any(c["deducted"] and c["contact_area"] == pytest.approx(1.2) for c in contacts) is deducted
    assert breakdown[str(beam.id)]["undetermined_contacts"] == 0


@pytest.mark.parametrize("other_y0,other_y1,expected", [
    (-0.1495, 0.1505, 1.2),  # 0.5mm の重なり
    (0.15, 0.45, 1.2),       # ぴったり接する
    (0.1505, 0.4505, 0.0),   # 0.5mm のすき間
], ids=["overlap_half_mm", "touching", "gap_half_mm"])
async def test_fast_and_sfcgal_paths_agree(async_db_session, other_y0, other_y1, expected):
    """高速の経路（区間演算）・SFCGAL の経路・壁の平面の面の経路が、同じ押し出しで同じ値を返す"""
    for stmt in (sq.CREATE_CALC_AREA_FUNC, sq.CREATE_CONTACT_AREA_FUNC, sq.CREATE_FAST_CONTACT_FUNC,
                 sq.CREATE_PLANAR_FACE_METRICS_FUNC, sq.CREATE_PLANAR_CONTACT_AREA_FUNC):
        await async_db_session.execute(stmt)
    row = (await async_db_session.execute(text("""
        WITH g AS (
            SELECT ST_GeomFromText('POLYGON Z ((0 0.15 0, 2 0.15 0, 2 0.15 0.6, 0 0.15 0.6, 0 0.15 0))') AS face,
                   ST_Extrude(ST_MakeEnvelope(0, :y0, 2, :y1), 0, 0, 0.6) AS other
        )
        SELECT pg_temp.fast_contact_area(face, 0, 1, 0, other) AS fast,
               pg_temp.safe_contact_area(face, 0, 1, 0, other) AS sfcgal,
               pg_temp.safe_planar_contact_area(face, 0, 1, 0, other) AS planar
        FROM g
    """), {"y0": other_y0, "y1": other_y1})).one()
    assert row.fast == pytest.approx(expected, abs=1e-6)
    assert row.sfcgal == pytest.approx(expected, abs=1e-4)
    assert row.planar == pytest.approx(expected, abs=1e-4)
