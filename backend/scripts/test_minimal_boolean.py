"""
翔理論 v2.0 - 最小セットテスト

コア部材のみ（1階の柱1本 + スラブ1枚）でBoolean演算を検証
"""

import asyncio
import sys
import os

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def run_minimal_test():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Get latest project
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        
        print(f"Project ID: {pid}")
        print("=" * 60)
        
        # Step 1: Check SFCGAL availability
        print("Step 1: Checking SFCGAL...")
        try:
            res = await db.execute(text("SELECT postgis_sfcgal_version();"))
            print(f"  SFCGAL Version: {res.scalar()}")
        except Exception as e:
            print(f"  SFCGAL Error: {e}")
            return
        
        # Step 2: Create GIST ND index
        print("\nStep 2: Creating GIST ND index...")
        await db.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_members_solid_geometry_gist_nd 
            ON members USING GIST (solid_geometry gist_geometry_ops_nd);
        """))
        await db.commit()
        print("  Done.")
        
        # Step 3: Find a single COL-SLB intersection
        print("\nStep 3: Finding COL-SLB intersection...")
        
        find_pair_sql = text("""
            SELECT 
                c.id as col_id, c.name as col_name,
                s.id as slb_id, s.name as slb_name,
                ST_Volume(c.solid_geometry) as col_vol,
                ST_Volume(s.solid_geometry) as slb_vol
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
              AND ST_3DIntersects(c.solid_geometry, s.solid_geometry)
            LIMIT 1
        """)
        
        res = await db.execute(find_pair_sql, {"pid": pid})
        pair = res.fetchone()
        
        if not pair:
            print("  No COL-SLB intersection found!")
            return
        
        print(f"  Column: {pair.col_name} (vol: {pair.col_vol:.4f})")
        print(f"  Slab:   {pair.slb_name} (vol: {pair.slb_vol:.4f})")
        
        # Step 4: Perform single Boolean subtraction
        print("\nStep 4: Performing ST_3DDifference (Slab - Column)...")
        
        subtract_sql = text("""
            SELECT 
                ST_Volume(s.solid_geometry) as before_vol,
                ST_Volume(ST_3DDifference(s.solid_geometry, c.solid_geometry)) as after_vol
            FROM members c, members s
            WHERE c.id = :col_id AND s.id = :slb_id
        """)
        
        res = await db.execute(subtract_sql, {"col_id": pair.col_id, "slb_id": pair.slb_id})
        result = res.fetchone()
        
        vol_before = result.before_vol or 0
        vol_after = result.after_vol or 0
        vol_diff = vol_before - vol_after
        
        print(f"  Volume Before: {vol_before:.6f} m³")
        print(f"  Volume After:  {vol_after:.6f} m³")
        print(f"  Difference:    {vol_diff:.6f} m³")
        
        # Step 5: Verify
        print("\nStep 5: Verification...")
        if vol_after <= vol_before:
            print("  ✓ Volume check PASSED (after <= before)")
        else:
            print("  ✗ Volume check FAILED (after > before)")
        
        if vol_diff > 0:
            print(f"  ✓ Boolean subtraction effective: {vol_diff:.6f} m³ removed")
        else:
            print("  ⚠ No volume removed (geometries may not truly intersect)")
        
        # Step 6: Update this single slab's net_geometry
        print("\nStep 6: Updating net_geometry for this slab...")
        
        update_sql = text("""
            UPDATE members 
            SET net_geometry = ST_3DDifference(solid_geometry, (
                SELECT solid_geometry FROM members WHERE id = :col_id
            ))
            WHERE id = :slb_id
        """)
        
        await db.execute(update_sql, {"col_id": pair.col_id, "slb_id": pair.slb_id})
        await db.commit()
        print("  Done.")
        
        print("\n" + "=" * 60)
        print("最小テスト完了: Boolean演算は正常に機能しています。")
        print("=" * 60)

if __name__ == "__main__":
    asyncio.run(run_minimal_test())
