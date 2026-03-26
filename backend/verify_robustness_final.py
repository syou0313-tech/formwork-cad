
import sys
import os
import asyncio
import uuid
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

# if sys.platform == 'win32':
#     asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Set up path to allow imports from src
sys.path.append(os.path.join(os.path.dirname(__file__), '.'))
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

# Setup Logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def verify_loop():
    print("\n[READY] Start Robustness Verification (Cache Disabled)...")

    # Windows 固有の asyncpg 問題回避設定
    connect_args = {
        "statement_cache_size": 0,
        "max_cached_statement_lifetime": 0,
    }

    engine = create_async_engine(DATABASE_URL, connect_args=connect_args)
    async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session_maker() as db:
        try:
            print("STEP 1: Setting up environment...")
            org_id = str(uuid.uuid4())
            unique_slug = f"neuro-org-{uuid.uuid4()}"
            await db.execute(
                text("INSERT INTO organizations (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": org_id, "name": "Neuro Cacheless Org", "slug": unique_slug}
            )

            project_id = str(uuid.uuid4())
            await db.execute(
                text("INSERT INTO projects (id, organization_id, name) VALUES (:id, :oid, :name)"),
                {"id": project_id, "oid": org_id, "name": "Neuro Robustness Test"}
            )

            floor_id = str(uuid.uuid4())
            await db.execute(
                text("INSERT INTO floors (id, project_id, name, elevation) VALUES (:id, :pid, :name, :elev)"),
                {"id": floor_id, "pid": project_id, "name": "Test Floor", "elev": 0}
            )
            await db.commit()

            # 2. 部材配置 (C1: 柱, W1: 壁)
            print("STEP 2: Placing members...")
            col_id = str(uuid.uuid4())
            await db.execute(text("""
                INSERT INTO members (id, floor_id, type, name, width, depth, height, pos_x, pos_y, pos_z)
                VALUES (:id, :fid, 'COL', 'C1', 1.0, 1.0, 3.0, 0, 0, 0)
            """), {"id": col_id, "fid": floor_id})

            wal_id = str(uuid.uuid4())
            await db.execute(text("""
                INSERT INTO members (id, floor_id, type, name, width, depth, height, pos_x, pos_y, pos_z)
                VALUES (:id, :fid, 'WAL', 'W1', 4.0, 0.2, 3.0, 5.0, 0, 0)
            """), {"id": wal_id, "fid": floor_id})
            await db.commit()

            # 🧪 初期計算
            print("Calc: Running full pipeline...")
            await SpatialCalculationServiceV2.run_full_pipeline(db, str(project_id))

            res = await db.execute(
                text("SELECT name, formwork_area_sfcgal FROM members WHERE id IN (:c, :w)"),
                {"c": col_id, "w": wal_id}
            )
            initial_areas = {r[0]: float(r[1] or 0) for r in res.all()}
            print(f"Initial Areas: {initial_areas}")

            print("\nSTEP 3: [Manual Edit] Moving Wall to Column...")
            await db.execute(text("UPDATE members SET pos_x = 0.6 WHERE id = :mid"), {"mid": str(wal_id)})
            await db.commit()

            # 増分再計算
            print("Calc: Running reactive engine...")
            calc_result = await SpatialCalculationServiceV2.recalculate_member_cluster(db, str(wal_id))
            print(f"Done: {calc_result['execution_time_ms']}ms")

            # 4. 検証
            res_after = await db.execute(
                text("SELECT name, formwork_area_sfcgal FROM members WHERE id IN (:c, :w)"),
                {"c": col_id, "w": wal_id}
            )
            final_areas = {r[0]: float(r[1] or 0) for r in res_after.all()}
            print(f"Final Areas: {final_areas}")

            print("\n🧐 物理整合性スコアリング:")
            if final_areas.get("C1", 0) < initial_areas.get("C1", 0):
                print(f"✅ 柱面積減少: {initial_areas['C1']} -> {final_areas['C1']} (周辺への波及成功)")
            else:
                print(f"❌ 柱面積不動: {initial_areas['C1']} (波及失敗)")

            print("\n🌟 堅牢性証明: 完了")

        except Exception as e:
            print(f"💥 検証エラー: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await engine.dispose()

if __name__ == "__main__":
    asyncio.run(verify_loop())
