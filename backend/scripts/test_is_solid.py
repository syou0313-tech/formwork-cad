"""
ST_IsSolid テスト - ST_3DDifference の結果が valid solid かどうかを確認
"""
import asyncio
import sys
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..'))
sys.path.insert(0, project_root)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings


async def test_is_solid():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("=" * 70)
    print("ST_IsSolid テスト - ST_3DDifference の結果検証")
    print("=" * 70)

    async with async_session() as db:
        pid = "e4efa319-2b61-446b-a56b-04e7a2be3d96"
        
        # Test: Check if ST_3DDifference result is a valid solid
        print("\n[TEST] ST_3DDifference 結果の ST_IsSolid 判定")
        print("-" * 50)
        
        sql = text("""
            SELECT 
                c.name as col_name,
                g.name as gir_name,
                ST_Volume(g.solid_geometry) as gir_vol,
                ST_Volume(c.solid_geometry) as col_vol,
                ST_Volume(ST_3DIntersection(g.solid_geometry, c.solid_geometry)) as intersection_vol,
                ST_IsSolid(ST_3DDifference(g.solid_geometry, c.solid_geometry)) as diff_is_solid,
                ST_Volume(ST_3DDifference(g.solid_geometry, c.solid_geometry)) as diff_vol
            FROM members c
            JOIN floors f_c ON c.floor_id = f_c.id
            JOIN members g ON g.type = 'GIR'
            JOIN floors f_g ON g.floor_id = f_g.id
            WHERE c.type = 'COL'
              AND f_c.project_id = :pid
              AND f_g.project_id = :pid
              AND ST_3DIntersects(c.solid_geometry, g.solid_geometry)
            LIMIT 10
        """)
        
        try:
            res = await db.execute(sql, {"pid": pid})
            rows = res.fetchall()
            
            print(f"  {'COL':<12} | {'GIR':<12} | {'GIR Vol':>8} | {'Int Vol':>8} | {'Diff Vol':>8} | IsSolid")
            print("-" * 75)
            
            solid_count = 0
            for r in rows:
                status = "YES" if r.diff_is_solid else "NO"
                if r.diff_is_solid:
                    solid_count += 1
                print(f"  {r.col_name:<12} | {r.gir_name:<12} | {r.gir_vol:>8.4f} | {r.intersection_vol:>8.4f} | {r.diff_vol:>8.4f} | {status}")
            
            print("-" * 75)
            print(f"  ST_IsSolid = TRUE: {solid_count} / {len(rows)}")
            
            if solid_count == 0:
                print("\n  [CRITICAL] ST_3DDifference の結果が全て invalid solid!")
                print("  これが減算量ゼロの直接原因です。")
                print("  フォールバック (clean_solid) が常に使用されています。")
        
        except Exception as e:
            print(f"  [ERROR] {e}")

        # Also test: What does ST_3DDifference return when inputs are clean solids?
        print("\n[TEST 2] clean_solid 同士での ST_3DDifference")
        print("-" * 50)
        
        sql2 = text("""
            WITH 
            clean_col AS (
                SELECT id, name,
                    ST_Translate(
                        ST_MakeSolid(ST_Extrude(
                            ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                            0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                        )),
                        0, 0, COALESCE(pos_z, 0)
                    ) as clean_geom
                FROM members WHERE type = 'COL'
            ),
            clean_gir AS (
                SELECT id, name,
                    ST_Translate(
                        ST_MakeSolid(ST_Extrude(
                            ST_MakeValid(ST_SnapToGrid(geometry, 0.001)),
                            0, 0, GREATEST(COALESCE(height, 3.0), 0.001)
                        )),
                        0, 0, COALESCE(pos_z, 0)
                    ) as clean_geom
                FROM members WHERE type = 'GIR'
            )
            SELECT 
                c.name as col_name,
                g.name as gir_name,
                ST_IsSolid(c.clean_geom) as col_is_solid,
                ST_IsSolid(g.clean_geom) as gir_is_solid,
                ST_3DIntersects(c.clean_geom, g.clean_geom) as intersects,
                ST_IsSolid(ST_3DDifference(g.clean_geom, c.clean_geom)) as diff_is_solid
            FROM clean_col c, clean_gir g
            WHERE ST_3DIntersects(c.clean_geom, g.clean_geom)
            LIMIT 10
        """)
        
        try:
            res = await db.execute(sql2)
            rows = res.fetchall()
            
            print(f"  {'COL':<12} | {'GIR':<12} | COL Solid | GIR Solid | Intersects | Diff Solid")
            print("-" * 80)
            
            for r in rows:
                print(f"  {r.col_name:<12} | {r.gir_name:<12} | {str(r.col_is_solid):>9} | {str(r.gir_is_solid):>9} | {str(r.intersects):>10} | {str(r.diff_is_solid)}")
        
        except Exception as e:
            print(f"  [ERROR] {e}")

        print("\n" + "=" * 70)


if __name__ == "__main__":
    asyncio.run(test_is_solid())
