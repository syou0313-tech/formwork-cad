"""Debug script to analyze face filtering and nudge check."""
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

async def debug():
    engine = create_async_engine('postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db')
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as db:
        # Create temp functions
        await db.execute(text("""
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
                v1x := ST_X(p1) - ST_X(p0); v1y := ST_Y(p1) - ST_Y(p0);
                v1z := COALESCE(ST_Z(p1), 0) - COALESCE(ST_Z(p0), 0);
                v2x := ST_X(p2) - ST_X(p1); v2y := ST_Y(p2) - ST_Y(p1);
                v2z := COALESCE(ST_Z(p2), 0) - COALESCE(ST_Z(p1), 0);
                nx := v1y * v2z - v1z * v2y;
                ny := v1z * v2x - v1x * v2z;
                nz := v1x * v2y - v1y * v2x;
                norm := sqrt(nx*nx + ny*ny + nz*nz);
                IF norm < 1e-9 THEN RETURN ST_MakePoint(0, 0, 0); END IF;
                RETURN ST_MakePoint(nx/norm, ny/norm, nz/norm);
            END;
            $$ LANGUAGE plpgsql IMMUTABLE;
        """))
        
        await db.execute(text("""
            CREATE OR REPLACE FUNCTION pg_temp.calc_3d_polygon_area(geom geometry)
            RETURNS float AS $$
            DECLARE
                ring geometry; n_points int;
                p0 geometry; pi geometry; pi1 geometry;
                area float := 0;
                vax float; vay float; vaz float;
                vbx float; vby float; vbz float;
                cx float; cy float; cz float;
                i int;
            BEGIN
                IF ST_GeometryType(geom) != 'ST_Polygon' THEN RETURN 0; END IF;
                ring := ST_ExteriorRing(geom);
                n_points := ST_NPoints(ring);
                IF n_points < 4 THEN RETURN 0; END IF;
                
                p0 := ST_PointN(ring, 1);
                FOR i IN 2..n_points-1 LOOP
                    pi := ST_PointN(ring, i);
                    pi1 := ST_PointN(ring, i+1);
                    vax := ST_X(pi) - ST_X(p0);
                    vay := ST_Y(pi) - ST_Y(p0);
                    vaz := COALESCE(ST_Z(pi), 0) - COALESCE(ST_Z(p0), 0);
                    vbx := ST_X(pi1) - ST_X(p0);
                    vby := ST_Y(pi1) - ST_Y(p0);
                    vbz := COALESCE(ST_Z(pi1), 0) - COALESCE(ST_Z(p0), 0);
                    cx := vay * vbz - vaz * vby;
                    cy := vaz * vbx - vax * vbz;
                    cz := vax * vby - vay * vbx;
                    area := area + 0.5 * sqrt(cx*cx + cy*cy + cz*cz);
                END LOOP;
                RETURN area;
            END;
            $$ LANGUAGE plpgsql IMMUTABLE;
        """))
        await db.commit()
        
        print("=== Face Analysis Debug ===")
        
        # Count total faces and area
        res = await db.execute(text("""
            WITH faces AS (
                SELECT m.id, m.type,
                       (ST_Dump(m.net_geometry)).geom AS face
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
            )
            SELECT COUNT(*), SUM(pg_temp.calc_3d_polygon_area(face))
            FROM faces
        """))
        row = res.one()
        print(f"Total faces (no filter): {row[0]}, Total area: {row[1]:.2f} m2")
        
        # With top/bottom filter using absolute nz
        res = await db.execute(text("""
            WITH faces AS (
                SELECT m.id, m.type,
                       (ST_Dump(m.net_geometry)).geom AS face,
                       pg_temp.calc_polygon_normal((ST_Dump(m.net_geometry)).geom) as normal
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
            )
            SELECT COUNT(*), SUM(pg_temp.calc_3d_polygon_area(face))
            FROM faces
            WHERE ABS(ST_Z(normal)) < 0.9
        """))
        row = res.one()
        print(f"Side faces only (|nz|<0.9): {row[0]}, Total area: {row[1]:.2f} m2")
        
        # Check normal distribution
        res = await db.execute(text("""
            WITH faces AS (
                SELECT m.id, m.type,
                       (ST_Dump(m.net_geometry)).geom AS face,
                       pg_temp.calc_polygon_normal((ST_Dump(m.net_geometry)).geom) as normal
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
            )
            SELECT 
                SUM(CASE WHEN ST_Z(normal) > 0.9 THEN 1 ELSE 0 END) as top_faces,
                SUM(CASE WHEN ST_Z(normal) < -0.9 THEN 1 ELSE 0 END) as bottom_faces,
                SUM(CASE WHEN ABS(ST_Z(normal)) < 0.9 THEN 1 ELSE 0 END) as side_faces,
                COUNT(*) as total
            FROM faces
        """))
        row = res.one()
        print(f"\nNormal direction breakdown:")
        print(f"  Top faces (nz > 0.9): {row[0]}")
        print(f"  Bottom faces (nz < -0.9): {row[1]}")
        print(f"  Side faces (|nz| < 0.9): {row[2]}")
        print(f"  Total: {row[3]}")
        
        # Check members with no side faces
        res = await db.execute(text("""
            WITH faces AS (
                SELECT m.id, m.type,
                       (ST_Dump(m.net_geometry)).geom AS face,
                       pg_temp.calc_polygon_normal((ST_Dump(m.net_geometry)).geom) as normal
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
            ),
            member_sides AS (
                SELECT id, type, 
                       SUM(CASE WHEN ABS(ST_Z(normal)) < 0.9 
                           THEN pg_temp.calc_3d_polygon_area(face) ELSE 0 END) as side_area
                FROM faces
                GROUP BY id, type
            )
            SELECT type, 
                   COUNT(*) as total,
                   SUM(CASE WHEN side_area > 0 THEN 1 ELSE 0 END) as with_sides,
                   SUM(CASE WHEN side_area = 0 THEN 1 ELSE 0 END) as no_sides
            FROM member_sides
            GROUP BY type
        """))
        print(f"\nMembers by side face availability:")
        for r in res.all():
            print(f"  {r[0]}: total={r[1]}, with_sides={r[2]}, no_sides={r[3]}")

asyncio.run(debug())
