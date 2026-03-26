"""
翔理論 - 精度削減テスト v2

結果をファイルに出力して確認可能にする
"""

import asyncio
import sys
import os
import time
import traceback

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

LOG_FILE = "scripts/precision_test_result.txt"

def log(msg):
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

async def run_test():
    # Clear log file
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write("")
    
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        try:
            # Get latest project
            res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
            pid = res.scalar()
            
            log("=" * 70)
            log("翔理論 - 精度削減(ST_ReducePrecision)による高速化テスト")
            log("=" * 70)
            log(f"Project ID: {pid}")
            
            # Step 1: Check SFCGAL
            log("\n【Step 1: SFCGAL バージョン確認】")
            res = await db.execute(text("SELECT postgis_sfcgal_version();"))
            sfcgal_ver = res.scalar()
            log(f"  SFCGAL: {sfcgal_ver}")
            
            # Step 2: Find test pair
            log("\n【Step 2: テスト対象ペアの検索】")
            find_pair_sql = text("""
                SELECT 
                    c.id as col_id, c.name as col_name,
                    s.id as slb_id, s.name as slb_name,
                    ST_NPoints(c.solid_geometry) as col_pts,
                    ST_NPoints(s.solid_geometry) as slb_pts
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
            
            log(f"  Column: {pair.col_name} (頂点数: {pair.col_pts})")
            log(f"  Slab:   {pair.slb_name} (頂点数: {pair.slb_pts})")
            
            elapsed1 = None
            elapsed2 = None
            
            # Step 3: Test Boolean WITH precision reduction FIRST (safer)
            log("\n【Step 3: Boolean演算テスト（ST_ReducePrecision 0.001適用）】")
            try:
                t2 = time.time()
                # Use 0.001 (1mm) instead of 0.0001 for faster test
                subtract_precision_sql = text("""
                    SELECT ST_Volume(
                        ST_3DDifference(
                            ST_ReducePrecision(s.solid_geometry, 0.001),
                            ST_ReducePrecision(c.solid_geometry, 0.001)
                        )
                    ) as result_vol
                    FROM members c, members s
                    WHERE c.id = :col_id AND s.id = :slb_id
                """)
                res = await db.execute(subtract_precision_sql, {"col_id": pair.col_id, "slb_id": pair.slb_id})
                result = res.fetchone()
                elapsed2 = time.time() - t2
                log(f"  結果体積: {result.result_vol:.6f} m³")
                log(f"  実行時間: {elapsed2:.2f} 秒")
            except Exception as e:
                log(f"  エラー: {e}")
                log(traceback.format_exc())
            
            # Step 4: Summary
            log("\n" + "=" * 70)
            log("【結果サマリー】")
            log("=" * 70)
            if elapsed2:
                if elapsed2 < 5:
                    log(f"  ✓ ST_ReducePrecision により {elapsed2:.2f}秒 で完了！")
                    log("  → これを全部材に適用することで高速化が期待できます。")
                else:
                    log(f"  ⚠ {elapsed2:.2f}秒かかりました。さらなる最適化が必要です。")
            else:
                log("  ✗ テスト失敗")
            
            log("\n結果を precision_test_result.txt に保存しました。")
            
        except Exception as e:
            log(f"エラー: {e}")
            log(traceback.format_exc())

if __name__ == "__main__":
    asyncio.run(run_test())
