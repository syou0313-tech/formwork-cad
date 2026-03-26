"""
多目的出力テスト

Standard/Net/Diffモードの動作確認
"""
import asyncio
import os
import sys
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
import logging

# Logging Config
logging.basicConfig(level=logging.DEBUG)
logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)
logging.getLogger("asyncio").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

from src.services.calculation_service import CalculationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2, CalculationMode

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")


async def test_multi_output():
    """多目的出力テスト"""
    print("=" * 60)
    print("Multi-Output Mode Test")
    print("=" * 60)

    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # テスト用プロジェクト作成
        project_id = uuid4()
        floor_id = uuid4()
        wall_id = uuid4()

        await db.execute(text("""
            INSERT INTO projects (id, name) VALUES (:id, 'Mode Test')
        """), {"id": project_id})

        await db.execute(text("""
            INSERT INTO floors (id, project_id, name, elevation)
            VALUES (:id, :pid, '1F', 0.0)
        """), {"id": floor_id, "pid": project_id})

        # 壁 (W=4.0, H=3.0, D=0.2) -> 表面積(片面) = 12m2
        # 型枠面積 = (W*H)*2 + (H*D)*2 + (W*D)*2 - (Col/Slab connections...) 
        # 単体では: (4*3)*2 + (3*0.2)*2 = 24 + 1.2 = 25.2 (側面含む)
        # 上面・下面は除外されるルールあり (V2 service)
        await db.execute(text("""
            INSERT INTO members (id, floor_id, type, name, width, height, depth,
                                pos_x, pos_y, pos_z)
            VALUES (:id, :fid, 'WAL', 'W1', 4.0, 3.0, 0.2,
                    0.0, 0.0, 0.0)
        """), {"id": wall_id, "fid": floor_id})
        
        # 開口部 (W=1.0, H=1.0) -> Area=1.0m2 (>0.5m2)
        # Standard: 控除される (Threshold=0.5)
        # Net: 控除される (Threshold=0.0)
        
        # 開口部 (W=0.6, H=0.6) -> Area=0.36m2 (<0.5m2)
        # Standard: 控除されない (面積減らない)
        # Net: 控除される (面積減る)
        
        await db.execute(text("""
            INSERT INTO openings (id, member_id, type, width, height, offset_x, offset_z)
            VALUES (:oid, :mid, 'AW', 0.6, 0.6, 0.0, 1.0)
        """), {"oid": uuid4(), "mid": wall_id})

        await db.commit()
        print(f"Created test project: {project_id}")

        # 1. Geometry Generation Pipeline
        print("Generating Geometry...")
        await SpatialCalculationServiceV2.generate_polygons_from_params(db, project_id)
        await SpatialCalculationServiceV2.generate_solids(db, project_id)
        await SpatialCalculationServiceV2.calculate_net_geometries_optimized(db, project_id)
        
        # 2. Standard Calculation (Persistence)
        # Standard Mode (Threshold=0.5): 0.36m2 Opening is IGNORED.
        print("\nRunning Standard Calculation (Persist)...")
        await SpatialCalculationServiceV2.calculate_formwork_areas(
            db, project_id, mode=CalculationMode.STANDARD
        )

        # 3. Validation
        print("\n--- 差分モード確認 (Diff Mode Check) ---")
        result_diff = await CalculationService.get_formwork_report(
            db, project_id, "diff"
        )
        
        std_area = result_diff.get('standard', {}).get('total_formwork_area')
        net_area = result_diff.get('net', {}).get('total_formwork_area')
        diff_val = result_diff.get('difference', {}).get('formwork_area')
        
        print(f"標準モード (Standard): {std_area} m2")
        print(f"実質モード (Net):      {net_area} m2")
        print(f"差分 (Diff):           {diff_val} m2")
        
        # Expected: Standard > Net
        # Opening Area = 0.36 m2
        # If Standard ignores it, and Net deducts it.
        # Difference should be approx 0.36 (actually slightly complex due to wall thickness faces being added/removed?)
        # 0.5m rule usually simply ignores the hole.
        # But if hole is deducted, we lose Face area (12*2 -> 11.64*2?) but gain partial side area inside hole?
        # Actually simplified logic usually just subtracts area.
        # Let's see the result.
        
        if diff_val > 0:
             print("[OK] 差分が検出されました (Standard > Net)")
        else:
             print("[NG] 差分が検出されませんでした (閾値ロジックを確認してください)")

        # クリーンアップ
        await db.execute(text("DELETE FROM openings WHERE member_id = :mid"), {"mid": wall_id})
        await db.execute(text("DELETE FROM members WHERE floor_id = :fid"), {"fid": floor_id})
        await db.execute(text("DELETE FROM floors WHERE project_id = :pid"), {"pid": project_id})
        await db.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
        await db.commit()
        
        if diff_val > 0:
            print("\nテスト成功 (TEST PASSED)")
        else:
            print("\nテスト失敗 (TEST FAILED)")

if __name__ == "__main__":
    # Windows log encoding fix
    sys.stdout.reconfigure(encoding='utf-8')
    asyncio.run(test_multi_output())
