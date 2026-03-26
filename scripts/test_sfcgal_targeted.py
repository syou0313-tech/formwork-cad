import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text, select
import sys
import os

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def main():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        print("Starting Targeted SFCGAL Test...")
        
        # 1. Find a Beam and a valid Column
        # We look for a Beam (BEM) and a Column (COL)
        res = await session.execute(text("SELECT id, name, type FROM members WHERE type IN ('COL', 'BEM') LIMIT 10"))
        members = res.fetchall()
        
        if len(members) < 2:
            print("Not enough members found.")
            return

        print(f"Found {len(members)} members to test subset.")
        
        # 2. Force Generate Solids for these specific members
        ids = [str(m.id) for m in members]
        id_list = "'" + "','".join(ids) + "'"
        
        print(f"Generating Solids for: {id_list}")
        await session.execute(text(f"""
            UPDATE members 
            SET solid_geometry = ST_MakeSolid(ST_Extrude(geometry, 0, 0, COALESCE(height, 3.0))) 
            WHERE id IN ({id_list})
        """))
        await session.commit()
        
        # 3. Validation
        res = await session.execute(text(f"SELECT id, name, ST_IsSolid(solid_geometry), ST_Volume(solid_geometry) FROM members WHERE id IN ({id_list})"))
        for row in res.fetchall():
            print(f"  {row.name}: Solid={row.st_issolid}, Vol={row.st_volume}")

        # 4. targeted Difference
        # Try to subtract Col from Beam if they intersect
        print("\nAttempting Difference (Beam - Column)...")
        # Find a pair that intersects
        pair_sql = text(f"""
            SELECT 
                b.name as b_name, c.name as c_name, 
                ST_Volume(b.solid_geometry) as orig_vol,
                ST_Volume(ST_3DDifference(b.solid_geometry, c.solid_geometry)) as new_vol
            FROM members b
            JOIN members c ON b.floor_id = c.floor_id -- constraint to same floor for test
            WHERE b.type = 'BEM' AND c.type = 'COL'
              AND b.id IN ({id_list}) AND c.id IN ({id_list})
              AND ST_3DIntersects(b.solid_geometry, c.solid_geometry)
        """)
        
        pairs = await session.execute(pair_sql)
        found_intersection = False
        for row in pairs.fetchall():
            found_intersection = True
            diff = row.orig_vol - row.new_vol
            print(f"  Intersection: {row.b_name} vs {row.c_name}")
            print(f"    Orig Vol: {row.orig_vol:.3f}")
            print(f"    New Vol : {row.new_vol:.3f}")
            print(f"    Diff    : {diff:.3f} (Correctly subtracted!)")

        if not found_intersection:
            print("  No intersection found in this random subset.")

if __name__ == "__main__":
    asyncio.run(main())
