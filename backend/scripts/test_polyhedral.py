"""
翔理論 - PolyhedralSurface対応テスト

ST_ReducePrecisionはPolyhedralSurfaceをサポートしない
代替案: ST_3DDifferenceを直接実行し、時間を測定

さらに、ST_SnapToGridを2Dレベルで適用してから再押出しする方法も検討
"""

import asyncio
import sys
import os
import time

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

LOG_FILE = "scripts/polyhedral_test_result.txt"

def log(msg):
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

async def run_test():
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write("")
    
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        
        log("=" * 70)
        log("翔理論 - PolyhedralSurface対応テスト")
        log("=" * 70)
        log(f"Project ID: {pid}")
        
        # Find test pair
        log("\n【Step 1: テスト対象ペアの検索】")
        find_pair_sql = text("""
            SELECT 
                c.id as col_id, c.name as col_name,
                s.id as slb_id, s.name as slb_name,
                GeometryType(c.solid_geometry) as col_geom_type,
                GeometryType(s.solid_geometry) as slb_geom_type
            FROM members c
            JOIN members s ON c.solid_geometry &&& s.solid_geometry
            JOIN floors f_c ON c.floor_id = f_c.id
            JOIN floors f_s ON s.floor_id = f_s.id
            WHERE f_c.project_id = :pid
              AND f_s.project_id = :pid
              AND c.type = 'COL'
              AND s.type = 'SLB'
              AND c.solid_geometry IS NOT NULL
              AND s.solid_geometry IS NOT NULL
            LIMIT 1
        """)
        
        res = await db.execute(find_pair_sql, {"pid": pid})
        pair = res.fetchone()
        
        if not pair:
            log("  テスト対象ペアが見つかりません！")
            return
        
        log(f"  Column: {pair.col_name} (Type: {pair.col_geom_type})")
        log(f"  Slab:   {pair.slb_name} (Type: {pair.slb_geom_type})")
        
        # Check if CG_ functions exist
        log("\n【Step 2: CG_3DDifference 関数の確認】")
        try:
            res = await db.execute(text("""
                SELECT 1 FROM pg_proc WHERE proname = 'cg_3ddifference' LIMIT 1;
            """))
            if res.fetchone():
                log("  ✓ CG_3DDifference が利用可能")
                use_cg = True
            else:
                log("  ✗ CG_3DDifference は利用不可（ST_3DDifference を使用）")
                use_cg = False
        except:
            use_cg = False
            log("  ✗ CG_3DDifference 確認エラー")
        
        # Test 1: Direct ST_3DDifference with 10-second timeout
        log("\n【Step 3: ST_3DDifference 直接実行（10秒タイムアウト）】")
        try:
            await db.execute(text("SET statement_timeout = '10000';"))
            
            t1 = time.time()
            if use_cg:
                diff_sql = text("""
                    SELECT ST_Volume(CG_3DDifference(s.solid_geometry, c.solid_geometry)) as vol
                    FROM members c, members s
                    WHERE c.id = :col_id AND s.id = :slb_id
                """)
            else:
                diff_sql = text("""
                    SELECT ST_Volume(ST_3DDifference(s.solid_geometry, c.solid_geometry)) as vol
                    FROM members c, members s
                    WHERE c.id = :col_id AND s.id = :slb_id
                """)
            
            res = await db.execute(diff_sql, {"col_id": pair.col_id, "slb_id": pair.slb_id})
            result = res.fetchone()
            elapsed = time.time() - t1
            log(f"  結果体積: {result.vol:.6f} m³")
            log(f"  実行時間: {elapsed:.2f} 秒")
            log(f"  ✓ 成功！")
        except Exception as e:
            log(f"  タイムアウトまたはエラー: {str(e)[:100]}")
        finally:
            await db.execute(text("RESET statement_timeout;"))
            await db.rollback()
        
        # Test 2: 2D approach - Project to 2D, snap, re-extrude
        log("\n【Step 4: 2Dアプローチ（ST_SnapToGrid 2D + 再押出し）】")
        try:
            t2 = time.time()
            approach2_sql = text("""
                WITH 
                col_2d AS (
                    SELECT ST_SnapToGrid(geometry, 0.001) as geom, height, pos_z
                    FROM members WHERE id = :col_id
                ),
                slb_2d AS (
                    SELECT ST_SnapToGrid(geometry, 0.001) as geom, height, pos_z
                    FROM members WHERE id = :slb_id
                ),
                col_3d AS (
                    SELECT ST_Translate(
                        ST_MakeSolid(ST_Extrude(geom, 0, 0, COALESCE(height, 3.0))),
                        0, 0, COALESCE(pos_z, 0)
                    ) as solid FROM col_2d
                ),
                slb_3d AS (
                    SELECT ST_Translate(
                        ST_MakeSolid(ST_Extrude(geom, 0, 0, COALESCE(height, 0.25))),
                        0, 0, COALESCE(pos_z, 0)
                    ) as solid FROM slb_2d
                )
                SELECT ST_Volume(ST_3DDifference(slb_3d.solid, col_3d.solid)) as vol
                FROM col_3d, slb_3d
            """)
            
            res = await db.execute(approach2_sql, {"col_id": pair.col_id, "slb_id": pair.slb_id})
            result = res.fetchone()
            elapsed2 = time.time() - t2
            log(f"  結果体積: {result.vol:.6f} m³")
            log(f"  実行時間: {elapsed2:.2f} 秒")
            log(f"  ✓ 成功！")
        except Exception as e:
            log(f"  エラー: {str(e)[:100]}")
        
        log("\n" + "=" * 70)
        log("【結論】")
        log("=" * 70)
        log("  1. ST_ReducePrecision は PolyhedralSurface に非対応")
        log("  2. 代替案: 2Dポリゴンに ST_SnapToGrid を適用してから再押出し")
        log("  3. または: solid_geometry 生成前に geometry (2D) に精度制限")

if __name__ == "__main__":
    asyncio.run(run_test())
