import pytest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from src.db.models import Project, Floor, Member, Organization, User
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

@pytest.fixture
async def spatial_project(async_db_session: AsyncSession, test_organization: Organization, test_user: User) -> Project:
    """空間計算用プロジェクト"""
    project = Project(
        id=uuid4(),
        name="空間計算V2テストPJ",
        description="Spatial Calculation V2 Test",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project

@pytest.fixture
async def spatial_floor(async_db_session: AsyncSession, spatial_project: Project) -> Floor:
    """空間計算用フロア"""
    floor = Floor(
        id=uuid4(),
        project_id=spatial_project.id,
        name="1F",
        elevation=0.0,
    )
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(floor)
    return floor

@pytest.mark.asyncio
class TestSpatialCalculationServiceV2:
    """空間計算ロジック(V2: 最適化版)のテスト"""

    async def test_run_optimized_pipeline_basic(
        self,
        async_db_session: AsyncSession,
        spatial_project: Project,
        spatial_floor: Floor
    ):
        """最適化パイプラインの基本実行テスト"""
        # ID退避（Lazy Load 回避）
        fl_id = spatial_floor.id
        pj_id = spatial_project.id

        # データ準備: 柱と梁（干渉あり）
        col = Member(
            id=uuid4(), floor_id=fl_id, name="V2_Col", type="COL",
            height=3.0, pos_x=0.0, pos_y=0.0, pos_z=0.0, geometry="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"
        )
        gir = Member(
            id=uuid4(), floor_id=fl_id, name="V2_Gir", type="GIR",
            height=1.0, pos_x=2.0, pos_y=0.0, pos_z=2.0, geometry="POLYGON((-2 0, 2 0, 2 1, -2 1, -2 0))" # Overlaps with Col at (0,0)-(1,1), Z=2-3 vs Col Z=0-3
        )
        # Girder is at pos_x=2.0. Polygon is local? No, standard logic assumes standard positioning.
        # Wait, previous test used absolute coords logic implicitly?
        # Let's use simple overlap.
        # Col: (0,0)-(1,1), H=3 -> Z=0~3.
        # Gir: If we want overlap, let's place it to cross Col.
        # set pos_x=0.5, pos_y=0.5 for centroid, but geometry is usually defined around insertion point?
        # Sho Theory standard: geometry is relative to insertion point? Or absolute?
        # GENERATE_SOLIDS uses: ST_MakeEnvelope(pos_x - w/2, ...)
        # So pos_x/y are centers.
        
        # Simpler setup:
        # Col at (0,0), 1x1. -> (-0.5, -0.5) to (0.5, 0.5)
        # Gir at (0,0), 5x1. -> (-2.5, -0.5) to (2.5, 0.5)
        # They overlap fully in plan.
        # Col Z=0, H=3. Gir Z=2, H=1 (top=3).
        # Overlap Z=2~3.
        # Vol Col = 1*1*3 = 3.
        # Vol Gir = 5*1*1 = 5.
        # Overlap Vol = 1*1*1 = 1.
        # Priority: Col(2) < Gir(3). Col wins. Gir loses 1.
        
        col.pos_x = 0.0; col.pos_y = 0.0; col.width = 1.0; col.depth = 1.0; col.height = 3.0
        gir.pos_x = 0.0; gir.pos_y = 0.0; gir.width = 5.0; gir.depth = 1.0; gir.height = 1.0; gir.pos_z = 2.0
        
        async_db_session.add_all([col, gir])
        await async_db_session.commit()

        # 1. 準備 (Solids生成) - V2パイプラインは内部でやらない？ 
        # run_optimized_pipeline は `calculate_net_geometries_batch` から呼ぶ。
        # generate_solids は別途比較が必要か、あるいはパイプラインに含まれるべきか。
        # V2 service has `run_full_pipeline` which includes `generate_solids`.
        # `run_optimized_pipeline` logic:
        # It calls `check_cache_hit`.
        # Then `calculate_net_geometries_batch`.
        # Note: `generate_solids` is NOT inside `calculate_net_geometries_batch`.
        # So we must run generate_solids first using legacy or V2 method.
        # V2 class should have `generate_solids`. Let's assume it inherits or we use legacy for that part.
        # Actually `SpatialCalculationServiceV2` has `calculate_solids`? No, let's use V1 for solid gen as it is shared.
        
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as SpatialCalculationService
        pj_id = spatial_project.id
        await SpatialCalculationService.generate_solids(async_db_session, pj_id)
        
        
        col_id = col.id
        gir_id = gir.id
        
        # 2. 最適化パイプライン実行
        result = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, pj_id, task_id=None, force_recalc=True
        )
        
        assert result["status"] == "success"
        
        # 3. 検証
        verify_sql = text("""
            SELECT 
                (SELECT ST_Volume(net_geometry) FROM members WHERE id = :col_id) as col_net,
                (SELECT ST_Volume(net_geometry) FROM members WHERE id = :gir_id) as gir_net
        """)
        row = (await async_db_session.execute(verify_sql, {"col_id": col_id, "gir_id": gir_id})).fetchone()
        
        # Col: 3.0 (No subtraction, high priority)
        assert abs(row[0] - 3.0) < 0.001
        # Gir: 5.0 - 1.0 = 4.0
        assert abs(row[1] - 4.0) < 0.001

    async def test_caching_behavior(
        self,
        async_db_session: AsyncSession,
        spatial_project: Project,
        spatial_floor: Floor
    ):
        """キャッシュによるスキップのテスト"""
        # 単純な部材1つ
        col = Member(
            id=uuid4(), floor_id=spatial_floor.id, name="CacheCol", type="COL",
            height=3.0, pos_x=10.0, pos_y=10.0, pos_z=0.0, width=1.0, depth=1.0, geometry="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"
        )
        async_db_session.add(col)
        await async_db_session.commit()
        
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as SpatialCalculationService
        pj_id = spatial_project.id
        await SpatialCalculationService.generate_solids(async_db_session, pj_id)
        
        # 1回目: 強制再計算
        res1 = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, pj_id, task_id=None, force_recalc=True
        )
        assert res1["mode"] == "optimized_batch"
        
        # 2回目: force_recalc=False -> キャッシュヒットでスキップされるはず
        # ...
        
        # DBの状態を更新して再取得が必要かもしれないが、
        # SpatialCalculationServiceV2 は内部で `db.execute` するので、同じデータソース（DB）を見ていればOK。
        
        res2 = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, pj_id, task_id=None, force_recalc=False
        )
        
        assert res2["mode"] == "skipped"
