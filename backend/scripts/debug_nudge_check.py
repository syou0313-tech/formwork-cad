"""Debug Nudge Check: How many faces are being excluded by contact check?"""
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
        
        await db.execute(text("""
            CREATE OR REPLACE FUNCTION pg_temp.calc_outward_normal(
                face_geom geometry, 
                solid_centroid geometry
            ) RETURNS geometry AS $$
            DECLARE
                raw_normal geometry;
                face_center geometry;
                to_center_x float; to_center_y float; to_center_z float;
                nx float; ny float; nz float;
                dot float;
            BEGIN
                raw_normal := pg_temp.calc_polygon_normal(face_geom);
                face_center := ST_Centroid(face_geom);
                
                to_center_x := ST_X(solid_centroid) - ST_X(face_center);
                to_center_y := ST_Y(solid_centroid) - ST_Y(face_center);
                to_center_z := COALESCE(ST_Z(solid_centroid), 0) - 
                               COALESCE(ST_Z(face_center), 0);
                
                nx := ST_X(raw_normal);
                ny := ST_Y(raw_normal);
                nz := COALESCE(ST_Z(raw_normal), 0);
                
                dot := nx * to_center_x + ny * to_center_y + nz * to_center_z;
                
                IF dot > 0 THEN
                    RETURN ST_MakePoint(-nx, -ny, -nz);
                ELSE
                    RETURN raw_normal;
                END IF;
            END;
            $$ LANGUAGE plpgsql IMMUTABLE;
        """))
        await db.commit()
        
        print("=== Nudge Check Debug ===")
        
        # Check contact ratio
        res = await db.execute(text("""
            WITH 
            member_centroids AS (
                SELECT 
                    m.id, m.type, m.net_geometry,
                    ST_MakePoint(
                        (ST_XMin(m.solid_geometry) + ST_XMax(m.solid_geometry)) / 2.0,
                        (ST_YMin(m.solid_geometry) + ST_YMax(m.solid_geometry)) / 2.0,
                        (ST_ZMin(m.solid_geometry) + ST_ZMax(m.solid_geometry)) / 2.0
                    ) as solid_centroid
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
                  AND m.solid_geometry IS NOT NULL
            ),
            faces AS (
                SELECT 
                    mc.id AS member_id, 
                    mc.type,
                    (ST_Dump(mc.net_geometry)).geom AS face,
                    mc.solid_centroid
                FROM member_centroids mc
            ),
            face_data AS (
                SELECT 
                    member_id, type, face,
                    pg_temp.calc_3d_polygon_area(face) AS face_area,
                    pg_temp.calc_outward_normal(face, solid_centroid) AS outward_normal,
                    ST_Centroid(face) AS face_center
                FROM faces
            ),
            filtered_faces AS (
                SELECT 
                    member_id, type, face, face_area, outward_normal, face_center
                FROM face_data
                WHERE face_area > 0.0001
                  AND NOT (ST_Z(outward_normal) > 0.9 AND type != 'PAR')
                  AND NOT (ST_Z(outward_normal) < -0.9 AND type IN ('FND', 'FGB'))
            ),
            nudge_check AS (
                SELECT 
                    ff.member_id, 
                    ff.face_area,
                    ST_Translate(
                        ff.face_center,
                        ST_X(ff.outward_normal) * 0.002,
                        ST_Y(ff.outward_normal) * 0.002,
                        COALESCE(ST_Z(ff.outward_normal), 0) * 0.002
                    ) AS nudge_point
                FROM filtered_faces ff
            ),
            contact_result AS (
                SELECT 
                    nc.member_id, 
                    nc.face_area,
                    EXISTS (
                        SELECT 1 FROM members m2 
                        WHERE m2.id != nc.member_id 
                          AND m2.solid_geometry IS NOT NULL
                          AND ST_3DIntersects(m2.solid_geometry, nc.nudge_point)
                    ) AS is_contact
                FROM nudge_check nc
            )
            SELECT 
                SUM(CASE WHEN is_contact THEN 1 ELSE 0 END) as contact_faces,
                SUM(CASE WHEN NOT is_contact THEN 1 ELSE 0 END) as valid_faces,
                COUNT(*) as total_faces,
                SUM(CASE WHEN is_contact THEN face_area ELSE 0 END) as contact_area,
                SUM(CASE WHEN NOT is_contact THEN face_area ELSE 0 END) as valid_area
            FROM contact_result
        """))
        row = res.one()
        print(f"Contact faces: {row[0]}")
        print(f"Valid faces: {row[1]}")
        print(f"Total faces: {row[2]}")
        print(f"Contact area: {row[3]:.2f} m2")
        print(f"Valid area: {row[4]:.2f} m2")
        
        # Sample some contact cases to understand what's happening
        res = await db.execute(text("""
            WITH 
            member_centroids AS (
                SELECT 
                    m.id, m.type, m.name, m.net_geometry,
                    ST_MakePoint(
                        (ST_XMin(m.solid_geometry) + ST_XMax(m.solid_geometry)) / 2.0,
                        (ST_YMin(m.solid_geometry) + ST_YMax(m.solid_geometry)) / 2.0,
                        (ST_ZMin(m.solid_geometry) + ST_ZMax(m.solid_geometry)) / 2.0
                    ) as solid_centroid
                FROM members m 
                JOIN floors f ON m.floor_id = f.id
                WHERE m.net_geometry IS NOT NULL
                  AND m.solid_geometry IS NOT NULL
                  AND m.type = 'COL'
                LIMIT 1
            ),
            faces AS (
                SELECT 
                    mc.id AS member_id, 
                    mc.type, mc.name,
                    (ST_Dump(mc.net_geometry)).geom AS face,
                    mc.solid_centroid
                FROM member_centroids mc
            ),
            face_data AS (
                SELECT 
                    member_id, type, name, face,
                    pg_temp.calc_3d_polygon_area(face) AS face_area,
                    pg_temp.calc_outward_normal(face, solid_centroid) AS outward_normal,
                    ST_Centroid(face) AS face_center
                FROM faces
            )
            SELECT 
                name, 
                COUNT(*) as total_faces,
                SUM(face_area) as total_area,
                SUM(CASE WHEN ST_Z(outward_normal) > 0.9 THEN 1 ELSE 0 END) as top_faces,
                SUM(CASE WHEN ST_Z(outward_normal) < -0.9 THEN 1 ELSE 0 END) as bottom_faces,
                SUM(CASE WHEN ABS(ST_Z(outward_normal)) <= 0.9 THEN 1 ELSE 0 END) as side_faces
            FROM face_data
            GROUP BY name
        """))
        print(f"\nSample COL member face breakdown:")
        for r in res.all():
            print(f"  {r[0]}: {r[1]} faces, area={r[2]:.2f}m2, top={r[3]}, bottom={r[4]}, side={r[5]}")

asyncio.run(debug())
