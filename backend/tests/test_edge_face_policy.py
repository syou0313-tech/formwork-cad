"""小口（部材の端の面）の基準どおりの扱いの回帰テスト（2026-11-06）

基準 第4編第2章第2節で決まる。案件ごとの選択は無く、保存済みの設定があっても読まない。
- 床板 (4)2): 底面だけ。外周の厚みは拾わない
- 梁 (3)2)、壁 (5)2)、基礎梁 (1)3)②: 接している部分は拾わず、空いている部分は拾う
期待値は寸法からの手計算。
"""
from uuid import uuid4

import pytest

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


async def _calculate(db, org, user, settings, mode=CalculationMode.STANDARD):
    project = Project(id=uuid4(), organization_id=org.id, name="小口の基準",
                      created_by=user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    column = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.6, depth=0.6, height=3.0, pos_x=0.0, pos_y=0.0, pos_z=1.5)
    beam = Member(id=uuid4(), floor_id=floor.id, type="GIR", name="G1",
                  width=3.0, depth=0.3, height=0.7, pos_x=1.8, pos_y=0.0, pos_z=2.65)
    slab = Member(id=uuid4(), floor_id=floor.id, type="SLB", name="S1",
                  width=4.0, depth=3.0, height=0.15, pos_x=20.0, pos_y=0.0, pos_z=2.925)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                  width=3.0, depth=0.2, height=3.0, pos_x=40.0, pos_y=0.0, pos_z=1.5)
    db.add_all([project, floor, column, beam, slab, wall])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, mode)
    return {"beam": areas[beam.id], "slab": areas[slab.id], "wall": areas[wall.id]}


@pytest.mark.parametrize("settings", [None, {"edge_face_policy": "include"}, {"edge_face_policy": "exclude"}])
async def test_edge_faces_follow_the_standard_and_ignore_saved_setting(
    async_db_session, test_organization, test_user, settings,
):
    areas = await _calculate(async_db_session, test_organization, test_user, settings)
    assert areas["beam"] == 5.31  # 底 .3×3＋側 .7×3×2＋先端 .3×.7（柱に接する端は拾わない）
    assert areas["slab"] == 12.00  # 底面 4×3 だけ
    assert areas["wall"] == 19.20  # 両面 3×3×2＋空いた両端 .2×3×2


async def test_net_mode_keeps_counting_every_side_face(async_db_session, test_organization, test_user):
    """NET は基準の補正層を使わない比較用の形状計算。従来どおり全ての側面を数える"""
    areas = await _calculate(async_db_session, test_organization, test_user, None, CalculationMode.NET)
    assert areas["slab"] == pytest.approx(12.00 + 0.15 * (4 + 3) * 2)
    # 底 .9＋側 4.2＋両端 .21×2 から、柱の接続 .21 を引く
    assert areas["beam"] == pytest.approx(0.9 + 4.2 + 0.42 - 0.21)
