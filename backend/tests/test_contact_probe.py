"""接続を見る押し出し（0.25mm）と、読取の誤差のすき間（2mm 以下）の試験（2026-11-12・計画の追記 7 の確認 H。
2026-11-13・計画の追記 10 ですき間を足した）。

固定する仕様:
- 立体の座標は 0.5mm の格子にそろえてある（spatial_queries.generated_solid_sql）。部材が接しているかは、面の外側
  CONTACT_PROBE_M（0.25mm＝格子の半分）〜CONTACT_REACH_M（2.25mm）の区間と相手の区間が交わるかで見る
  （spatial_queries.contact_reach_sql）。ぴったり接する面（0）と 0.5mm の重なりは接続（台帳 5）
- 相手が面を 0.5mm 越えて重なる時も接続。2026-11-12 まで押し出しが 1mm で、0.5mm の重なりを接続として拾わず、
  重なった相手の薄い部分の面と同じ位置の型枠を 2 回数えていた（岐阜薬科大学の照合で 5 部材）
- 2mm 以下のすき間も接続（AI が読んだ位置の誤差・CONTACT_GAP_M）。2.5mm は接続でない。2026-11-12 まで 0.5mm 以上の
  すき間は接続にならず、梁の端などを型枠に数えていた（岐阜薬科大学の照合で 28 部材・7.12㎡・台帳 10）。
  すき間で接続とみなした接続は、根拠に gap_mm（すき間の mm）が残る
- 幾何 B の接続の判定（fast_contact_area・safe_contact_area・safe_planar_contact_area・壁の接触の帯）が同じ値を使う。
  積算式 A は座標を格子にそろえずに見る比べるための値なので 1mm のまま（第 2 版の一覧・計画の追記 7 のレビューの指摘）

期待値は矩形の独立の手計算（製品のコードを使わない）:
  梁 GIR 2.0(x)×0.3(y)×0.6(z)、中心 (1, 0, 0.3) → x 0..2 / y -0.15..0.15 / z 0..0.6
    底 2×0.3=0.6、側面 2×0.6=1.2 が 2 面、空いた端 0.3×0.6=0.18 が 2 面 → 計 3.36
  壁 WAL（あとの部分）2.0×0.3×0.6 を y だけずらして置く:
    中心 y 0.0005 → y -0.1495..0.1505（梁の +y の面を 0.5mm 越えて重なる）→ 接続 2×0.6=1.2 > 1.0 で引く → 2.16
    中心 y 0.3    → y 0.15..0.45（ぴったり接する）→ 同じく 2.16
    中心 y 0.3005〜0.302 → 0.5〜2.0mm のすき間 → 接続（読取の誤差）→ 2.16
    中心 y 0.3025 → 2.5mm のすき間 → 接続なし → 3.36
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CONTACT_GAP_M, CONTACT_PROBE_M, CONTACT_REACH_M
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def test_probe_is_half_of_the_coordinate_grid():
    """押し出しは座標の格子 0.5mm の半分。0 と 0.5mm の間にあるので、どちらとも取り違えない"""
    assert CONTACT_PROBE_M == pytest.approx(0.0005 / 2)


def test_reading_gap_is_two_millimetres_with_half_a_grid_of_margin():
    """接しているとみなすすき間は 2mm。届く距離は格子の半分の余裕を足した 2.25mm（2.0mm を拾い 2.5mm を拾わない）"""
    assert CONTACT_GAP_M == pytest.approx(0.002)
    assert CONTACT_REACH_M == 0.00225
    assert str(CONTACT_REACH_M) == "0.00225"   # SQL に書く値に 2 進の端数が付かない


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


@pytest.mark.parametrize("wall_y,expected,deducted,gap_mm", [
    (0.0005, 2.16, True, None),   # 梁の面を 0.5mm 越えて重なる（2026-11-12 まで 3.36）
    (0.3, 2.16, True, None),      # ぴったり接する（前と同じ）
    (0.3005, 2.16, True, 0.5),    # 0.5mm のすき間（読取の誤差・2026-11-12 まで 3.36）
    (0.301, 2.16, True, 1.0),     # 1.0mm のすき間
    (0.3015, 2.16, True, 1.5),    # 1.5mm のすき間
    (0.302, 2.16, True, 2.0),     # 2.0mm のすき間（いちばん広い読取の誤差）
    (0.3025, 3.36, False, None),  # 2.5mm のすき間（接続でない）
], ids=["overlap_half_mm", "touching", "gap_half_mm", "gap_1mm", "gap_1_5mm", "gap_2mm", "gap_2_5mm"])
async def test_geometry_b_beam_face_and_wall(async_db_session, probe_project, wall_y, expected, deducted, gap_mm):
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
    # すき間で接続とみなした接続だけに、すき間の幅の印が付く（ぴったり・重なりには付かない）
    assert [c.get("gap_mm") for c in contacts if c["deducted"]] == ([gap_mm] if deducted else [])


@pytest.mark.parametrize("other_y0,other_y1,expected", [
    (-0.1495, 0.1505, 1.2),  # 0.5mm の重なり
    (0.15, 0.45, 1.2),       # ぴったり接する
    (0.1505, 0.4505, 1.2),   # 0.5mm のすき間（読取の誤差）
    (0.152, 0.452, 1.2),     # 2.0mm のすき間
    (0.1525, 0.4525, 0.0),   # 2.5mm のすき間（接続でない）
], ids=["overlap_half_mm", "touching", "gap_half_mm", "gap_2mm", "gap_2_5mm"])
async def test_fast_and_sfcgal_paths_agree(async_db_session, other_y0, other_y1, expected):
    """高速の経路（区間演算）・SFCGAL の経路・壁の平面の面の経路が、同じ判定で同じ値を返す"""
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


async def test_candidate_box_widens_in_height_too(async_db_session):
    """候補の絞り込みの箱（reach_box_sql）は高さの向きにも広がる（床板の底と下の壁の上端の 2mm のすき間を落とさない）"""
    row = (await async_db_session.execute(text(f"""
        WITH g AS (SELECT ST_GeomFromText('POLYGON Z ((0 0 1, 1 0 1, 1 1 1, 0 1 1, 0 0 1))') AS face,
                          ST_Extrude(ST_MakeEnvelope(0, 0, 1, 1), 0, 0, 0.998) AS below_2mm,
                          ST_Extrude(ST_MakeEnvelope(0, 0, 1, 1), 0, 0, 0.9975) AS below_2_5mm)
        SELECT below_2mm &&& {sq.reach_box_sql('face')} AS near, below_2mm &&& face AS plain,
               below_2_5mm &&& {sq.reach_box_sql('face')} AS far
        FROM g
    """))).one()
    assert row.near is True and row.plain is False and row.far is False
