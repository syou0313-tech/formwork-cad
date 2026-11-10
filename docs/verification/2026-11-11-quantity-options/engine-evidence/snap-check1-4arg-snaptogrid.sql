\pset footer off
-- 旧の式（generated_solid_sql と同じ）と、4 引数の ST_SnapToGrid で 3 次元の 0.0005 格子へ揃えた式
CREATE TEMP TABLE m (name text, geometry geometry, height float8, pos_z float8, elevation float8);
INSERT INTO m VALUES
 ('beam h.7 z-.25',  ST_SnapToGrid(ST_MakeEnvelope(0,-0.15,4,0.15,0),0.0005), 0.7, -0.25, 0),
 ('slab h.15 z.025', ST_SnapToGrid(ST_MakeEnvelope(0,0.15,4,3.15,0),0.0005), 0.15, 0.025, 0),
 ('odd h1.001',      ST_SnapToGrid(ST_MakeEnvelope(-0.5,-0.5,0.5,0.5,0),0.0005), 1.001, 0, 0),
 ('circle col',      ST_SnapToGrid(ST_Buffer(ST_MakePoint(1,1),0.3,8),0.0005), 3.0, 1.5, 3.5),
 ('Lshape wall',     ST_GeomFromText('POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))'), 3.0, 1.5, 0);
CREATE TEMP TABLE s AS
SELECT name,
  ST_MakeSolid(ST_Translate(ST_Extrude(ST_Force3D(ST_MakeValid(ST_SnapToGrid(geometry, 0.0005))), 0, 0,
     GREATEST(ROUND(COALESCE(height, 3.0)::numeric, 3)::float, 0.001)), 0, 0,
     (ROUND(COALESCE(pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(elevation, 0)::numeric, 3)
      - GREATEST(ROUND(COALESCE(height, 3.0)::numeric, 3), 0.001) / 2.0)::float)) AS old_solid,
  ST_MakeSolid(ST_SnapToGrid(ST_Translate(ST_Extrude(ST_Force3D(ST_MakeValid(ST_SnapToGrid(geometry, 0.0005))), 0, 0,
     GREATEST(ROUND(COALESCE(height, 3.0)::numeric, 3)::float, 0.001)), 0, 0,
     (ROUND(COALESCE(pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(elevation, 0)::numeric, 3)
      - GREATEST(ROUND(COALESCE(height, 3.0)::numeric, 3), 0.001) / 2.0)::float),
     ST_MakePoint(0,0,0,0), 0.0005, 0.0005, 0.0005, 0)) AS new_solid
FROM m;
SELECT name, ST_ZMin(old_solid)::text old_zmin, ST_ZMax(old_solid)::text old_zmax,
       ST_ZMin(new_solid)::text new_zmin, ST_ZMax(new_solid)::text new_zmax,
       GeometryType(new_solid) gtype, ST_NumGeometries(old_solid) old_faces, ST_NumGeometries(new_solid) new_faces,
       ST_NPoints(old_solid) old_pts, ST_NPoints(new_solid) new_pts,
       ST_IsClosed(new_solid) closed, ST_IsSolid(new_solid) solid_flag,
       ST_Volume(old_solid) old_vol, ST_Volume(new_solid) new_vol,
       ST_XMin(old_solid)=ST_XMin(new_solid) AND ST_XMax(old_solid)=ST_XMax(new_solid)
         AND ST_YMin(old_solid)=ST_YMin(new_solid) AND ST_YMax(old_solid)=ST_YMax(new_solid) AS xy_unchanged
FROM s ORDER BY name;
-- ST_SnapToGrid のみ（ST_MakeSolid で包まない）で立体の印が残るか
SELECT name, ST_IsSolid(ST_SnapToGrid(new_solid, ST_MakePoint(0,0,0,0), 0.0005, 0.0005, 0.0005, 0)) AS flag_kept_by_snap_alone,
       ST_AsEWKB(ST_SnapToGrid(new_solid, ST_MakePoint(0,0,0,0), 0.0005, 0.0005, 0.0005, 0)) = ST_AsEWKB(new_solid) AS idempotent
FROM s ORDER BY name;
-- 梁の上端と床板の上端が一致するか（旧は 0.09999999999999998 と 0.1）
SELECT (SELECT ST_ZMax(old_solid) FROM s WHERE name LIKE 'beam%') = (SELECT ST_ZMax(old_solid) FROM s WHERE name LIKE 'slab%') AS old_tops_equal,
       (SELECT ST_ZMax(new_solid) FROM s WHERE name LIKE 'beam%') = (SELECT ST_ZMax(new_solid) FROM s WHERE name LIKE 'slab%') AS new_tops_equal;
-- 3D 交差・差分（SFCGAL）が新しい立体で動くか
SELECT 'CG_3DIntersection' AS op,
  ST_Volume(ST_MakeSolid(CG_3DIntersection(b.new_solid, l.new_solid))) AS vol
FROM s b, s l WHERE b.name LIKE 'beam%' AND l.name LIKE 'slab%';
SELECT 'CG_3DDifference beam-circle' AS op, ST_Volume(CG_3DDifference(c.new_solid, ST_MakeSolid(ST_Translate(c.new_solid, 0.1,0,0)))) AS vol
FROM s c WHERE c.name LIKE 'circle%';
SELECT 'Lshape volume' AS op, ST_Volume(new_solid) FROM s WHERE name LIKE 'Lshape%';
