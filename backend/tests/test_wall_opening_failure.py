"""開口の形状生成に失敗したとき、旧数量を新計算成功として確定しない。"""
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from test_rule_acceptance import _add_opening, _project_member


@pytest.mark.parametrize("path", ["pipeline", "nonbatch"])
async def test_missing_opening_geometry_stops_calculation(
    async_db_session, test_organization, monkeypatch, path,
):
    db = async_db_session
    project, wall = await _project_member(db, test_organization, "WAL", "include")
    wall_id = wall.id
    await _add_opening(db, wall)
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await db.execute(text("UPDATE members SET formwork_area_sfcgal=99 WHERE id=:id"), {"id": wall.id})
    await db.commit()
    # 実際の3D形状生成が失敗してNULLのままになった境界を模擬する。
    # 面差分/保存/例外処理は製品の実DB経路を通す。
    monkeypatch.setattr(OpeningProcessingService, "ensure_wkt_for_project", AsyncMock(return_value=None))
    with pytest.raises(SQLAlchemyError, match="Wall opening geometry is missing"):
        if path == "pipeline":
            await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
        else:
            await Spatial.calculate_net_geometries_optimized(db, project.id)
    await db.rollback()
    saved = (await db.execute(text(
        "SELECT formwork_area_sfcgal, geometry_hash FROM members WHERE id=:id"
    ), {"id": wall_id})).one()
    assert saved.formwork_area_sfcgal == 99
    assert saved.geometry_hash is None
    assert (await db.execute(text(
        "SELECT count(*) FROM calculation_reasons WHERE member_id=:id AND calculation_type='formwork_b'"
    ), {"id": wall_id})).scalar_one() == 0
