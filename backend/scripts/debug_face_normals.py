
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
        # First, create the normal function
        await conn.execute(text("""
        CREATE OR REPLACE FUNCTION pg_temp.calc_polygon_normal(geom geometry)
        RETURNS geometry AS $$
        DECLARE
            p0 geometry; p1 geometry; p2 geometry;
            v1x float; v1y float; v1z float;
            v2x float; v2y float; v2z float;
            nx float; ny float; nz float;
            norm float;
        BEGIN
            IF ST_NPoints(geom) < 4 THEN RETURN ST_MakePoint(0, 0, 0); END IF;
            p0 := ST_PointN(ST_ExteriorRing(geom), 1);
            p1 := ST_PointN(ST_ExteriorRing(geom), 2);
            p2 := ST_PointN(ST_ExteriorRing(geom), 3);
            v1x := ST_X(p1) - ST_X(p0); v1y := ST_Y(p1) - ST_Y(p0); v1z := ST_Z(p1) - ST_Z(p0);
            v2x := ST_X(p2) - ST_X(p1); v2y := ST_Y(p2) - ST_Y(p1); v2z := ST_Z(p2) - ST_Z(p1);
            nx := v1y * v2z - v1z * v2y;
            ny := v1z * v2x - v1x * v2z;
            nz := v1x * v2y - v1y * v2x;
            norm := sqrt(nx*nx + ny*ny + nz*nz);
            IF norm < 1e-9 THEN RETURN ST_MakePoint(0, 0, 0); END IF;
            RETURN ST_MakePoint(nx/norm, ny/norm, nz/norm);
        END;
        $$ LANGUAGE plpgsql IMMUTABLE;
        """))
        await conn.commit()
        
        print("=== Detailed Face Analysis ===")
        
        # Check first 10 faces with their normal Z values
        res = await conn.execute(text("""
            WITH faces AS (
                SELECT 
                    m.id, m.name, m.type,
                    (ST_Dump(m.net_geometry)).geom AS face,
                    pg_temp.calc_polygon_normal((ST_Dump(m.net_geometry)).geom) AS normal
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
                LIMIT 30
            )
            SELECT 
                name, type,
                ST_Area(face) as face_area,
                ST_Z(normal) as nz,
                ST_X(normal) as nx,
                ST_Y(normal) as ny,
                ABS(ST_Z(normal)) < 0.9 as is_side
            FROM faces
            ORDER BY face_area DESC
        """))
        rows = res.fetchall()
        print(f"{'Name':<10} {'Type':<5} {'Area':>10} {'NZ':>8} {'NX':>8} {'NY':>8} {'IsSide'}")
        print("-" * 70)
        for r in rows:
            print(f"{r[0]:<10} {r[1]:<5} {r[2]:>10.4f} {r[3]:>8.4f} {r[4]:>8.4f} {r[5]:>8.4f} {r[6]}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
