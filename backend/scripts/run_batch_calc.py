"""
翔理論 - バッチSQL計算パイプライン

全部材を一括処理するバッチSQLで高速化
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

LOG_FILE = "scripts/batch_calc_result.txt"

def log(msg):
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

async def run_batch_calculation():
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write("")
    
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        proj = res.fetchone()
        pid = proj.id
        
        log("=" * 70)
        log("翔理論 - バッチSQL計算パイプライン")
        log("=" * 70)
        log(f"Project: {proj.name}")
        log(f"ID: {pid}")
        
        total_start = time.time()
        
        # Step 1: Initialize net_geometry = solid_geometry
        log("\n【Step 1: net_geometry 初期化】")
        t1 = time.time()
        init_sql = text("""
            UPDATE members m
            SET net_geometry = solid_geometry
            FROM floors f
            WHERE m.floor_id = f.id 
              AND f.project_id = :pid
              AND m.solid_geometry IS NOT NULL;
        """)
        await db.execute(init_sql, {"pid": pid})
        await db.commit()
        log(f"  完了: {time.time() - t1:.2f} 秒")
        
        # Step 2: Priority-based batch subtraction
        # Process each target type in one SQL statement
        priority_chain = [
            ('GIR', ['COL']),
            ('BEM', ['COL', 'GIR']),
            ('WAL', ['COL', 'GIR', 'BEM']),
            ('SLB', ['COL', 'GIR', 'BEM', 'WAL', 'STR', 'PIT', 'OTH']),
            ('OTH', ['COL', 'GIR', 'BEM', 'WAL']),
            ('PAR', ['COL', 'WAL']),
        ]
        
        log("\n【Step 2: 優先度ベース バッチ減算】")
        for target_type, subtrahend_types in priority_chain:
            subtrahend_list = "', '".join(subtrahend_types)
            
            t_start = time.time()
            
            # Count targets first
            count_sql = text(f"""
                SELECT COUNT(*) FROM members t
                JOIN floors f ON t.floor_id = f.id
                WHERE f.project_id = :pid AND t.type = :target_type
                  AND t.solid_geometry IS NOT NULL
            """)
            res = await db.execute(count_sql, {"pid": pid, "target_type": target_type})
            target_count = res.scalar()
            
            if target_count == 0:
                log(f"  {target_type}: 0件 (スキップ)")
                continue
            
            # Batch subtraction using single SQL
            batch_sql = text(f"""
                WITH subtrahend_union AS (
                    SELECT 
                        t.id as target_id,
                        ST_3DUnion(ST_Collect(s.solid_geometry)) as union_geom
                    FROM members t
                    JOIN floors f_t ON t.floor_id = f_t.id
                    LEFT JOIN members s ON s.solid_geometry &&& t.solid_geometry
                        AND ST_3DIntersects(s.solid_geometry, t.solid_geometry)
                    LEFT JOIN floors f_s ON s.floor_id = f_s.id
                    WHERE f_t.project_id = :pid
                      AND t.type = :target_type
                      AND t.solid_geometry IS NOT NULL
                      AND (s.id IS NULL OR (
                          f_s.project_id = :pid
                          AND s.type IN ('{subtrahend_list}')
                          AND s.solid_geometry IS NOT NULL
                      ))
                    GROUP BY t.id
                )
                UPDATE members m
                SET net_geometry = CASE 
                    WHEN su.union_geom IS NOT NULL AND NOT ST_IsEmpty(su.union_geom)
                    THEN ST_3DDifference(m.solid_geometry, su.union_geom)
                    ELSE m.solid_geometry
                END
                FROM subtrahend_union su
                WHERE m.id = su.target_id;
            """)
            
            try:
                await db.execute(batch_sql, {"pid": pid, "target_type": target_type})
                await db.commit()
                elapsed = time.time() - t_start
                log(f"  {target_type}: {target_count}件 → {elapsed:.2f} 秒")
            except Exception as e:
                await db.rollback()
                log(f"  {target_type}: エラー ({str(e)[:50]}...)")
        
        # Step 3: Verification
        log("\n【Step 3: 検証】")
        t3 = time.time()
        verify_sql = text("""
            SELECT 
                COALESCE(SUM(ST_Volume(solid_geometry)), 0) as v_solid,
                COALESCE(SUM(ST_Volume(net_geometry)), 0) as v_net,
                COUNT(*) FILTER (WHERE net_geometry IS NULL) as null_count,
                COUNT(*) FILTER (WHERE net_geometry IS NOT NULL AND NOT ST_IsValid(net_geometry)) as invalid_count
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
        """)
        res = await db.execute(verify_sql, {"pid": pid})
        v = res.fetchone()
        
        v_solid = float(v.v_solid) if v.v_solid else 0
        v_net = float(v.v_net) if v.v_net else 0
        v_diff = v_solid - v_net
        
        log(f"  Solid総体積: {v_solid:.4f} m³")
        log(f"  Net総体積:   {v_net:.4f} m³")
        log(f"  減算量:      {v_diff:.4f} m³")
        log(f"  NULL件数:    {v.null_count}")
        log(f"  無効形状:    {v.invalid_count}")
        
        if v_net <= v_solid and v.invalid_count == 0:
            log("  ✓ 検証 PASSED")
        else:
            log("  ✗ 検証 FAILED")
        
        log(f"  検証時間: {time.time() - t3:.2f} 秒")
        
        # Summary
        total_elapsed = time.time() - total_start
        log("\n" + "=" * 70)
        log("【結果サマリー】")
        log("=" * 70)
        log(f"総実行時間: {total_elapsed:.2f} 秒")
        log(f"体積減算率: {(v_diff / v_solid * 100):.2f}%" if v_solid > 0 else "N/A")
        log("=" * 70)

if __name__ == "__main__":
    asyncio.run(run_batch_calculation())
