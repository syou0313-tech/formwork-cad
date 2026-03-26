
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def main():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL not set")
        return
        
    if "postgresql://" in db_url and "asyncpg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
        
    engine = create_async_engine(db_url)
    
    async with engine.connect() as conn:
        print("=== ST_3DArea Test on Members ===")
        
        # Test on solid_geometry (should always be a valid solid)
        res = await conn.execute(text("""
            SELECT m.id, m.name, 
                   ST_GeometryType(m.solid_geometry) as solid_type,
                   ST_3DArea(m.solid_geometry) as solid_area,
                   ST_GeometryType(m.net_geometry) as net_type,
                   ST_3DArea(m.net_geometry) as net_area
            FROM members m 
            JOIN floors f ON m.floor_id = f.id
            WHERE m.solid_geometry IS NOT NULL
            LIMIT 10
        """))
        rows = res.fetchall()
        for r in rows:
            print(f"  ID: {str(r[0])[:8]}... Name: {r[1]} | Solid: {r[2]} ({r[3]:.2f}m2) | Net: {r[4]} ({r[5]:.2f}m2 if r[5] else 'NULL')")

        # Total area check
        res = await conn.execute(text("""
            SELECT SUM(ST_3DArea(solid_geometry)), SUM(ST_3DArea(net_geometry))
            FROM members m JOIN floors f ON m.floor_id = f.id
            WHERE m.solid_geometry IS NOT NULL
        """))
        sums = res.fetchone()
        print(f"\nTotal Solid Area: {sums[0]}")
        print(f"Total Net Area:   {sums[1]}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
