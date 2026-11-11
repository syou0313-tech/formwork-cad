"""開口の形状生成に失敗したとき、旧数量を新計算成功として確定しない。

2026-11-11: 失敗した壁だけを「立体計算できなかった部材」にして、計算は続ける（それまでは案件全体の計算を止めていた）。
旧数量を採用しない・再利用の印を保存しない・幾何の根拠を書かない、は変わらない。
"""
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

from src.services.opening_service import OpeningProcessingService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from test_rule_acceptance import _add_opening, _project_member


@pytest.mark.parametrize("path", ["pipeline", "nonbatch"])
async def test_missing_opening_geometry_marks_only_that_wall_and_never_publishes_old_quantity(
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
    project_id = project.id
    if path == "pipeline":
        result = await Spatial.run_optimized_pipeline(db, project_id, force_recalc=True)
        assert [item["id"] for item in result["geometry_failed_members"]] == [str(wall_id)]
        assert result["cache_ineligible_count"] == 1
    else:
        await Spatial.calculate_net_geometries_optimized(db, project_id)
        await db.commit()
    assert [item["id"] for item in await Spatial.geometry_failed_members(db, project_id)] == [str(wall_id)]
    saved = (await db.execute(text(
        "SELECT formwork_area_sfcgal, geometry_hash, net_geometry IS NULL AS no_net FROM members WHERE id=:id"
    ), {"id": wall_id})).one()
    assert saved.formwork_area_sfcgal == 99
    assert saved.geometry_hash is None
    assert saved.no_net
    errors = (await db.execute(text(
        "SELECT reasoning FROM calculation_reasons WHERE member_id=:id AND calculation_type='formwork_b_error'"
    ), {"id": wall_id})).scalars().all()
    assert len(errors) == 1 and "立体差分を計算できません" in errors[0]
    assert (await db.execute(text(
        "SELECT count(*) FROM calculation_reasons WHERE member_id=:id AND calculation_type='formwork_b'"
    ), {"id": wall_id})).scalar_one() == 0
