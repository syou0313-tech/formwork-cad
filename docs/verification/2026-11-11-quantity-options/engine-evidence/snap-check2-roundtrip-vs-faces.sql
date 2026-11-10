\pset footer off
SELECT 'polygon Z snap ok' AS t, ST_AsText(ST_SnapToGrid(ST_GeomFromText('POLYGON Z((0 0 0.09999999999999998,1 0 0.09999999999999998,1 1 0.1,0 0 0.09999999999999998))'), ST_MakePoint(0,0,0,0), 0.0005,0.0005,0.0005,0), 17);
SELECT 'astext4' AS t, ST_AsText(ST_MakePoint(0.09999999999999998, -199.99450000000002, 3.0000000000000004), 4);
SELECT 'astext4 negzero' AS t, ST_AsText(ST_MakePoint(-0.0, 1e-17, -1e-17), 4);
CREATE TEMP TABLE m (name text, geometry geometry, height float8, pos_z float8, elevation float8);
INSERT INTO m VALUES
 ('beam h.7 z-.25',  ST_SnapToGrid(ST_MakeEnvelope(0,-0.15,4,0.15,0),0.0005), 0.7, -0.25, 0),
 ('slab h.15 z.025', ST_SnapToGrid(ST_MakeEnvelope(0,0.15,4,3.15,0),0.0005), 0.15, 0.025, 0),
 ('odd h1.001',      ST_SnapToGrid(ST_MakeEnvelope(-0.5,-0.5,0.5,0.5,0),0.0005), 1.001, 0, 0),
 ('circle col',      ST_SnapToGrid(ST_Buffer(ST_MakePoint(1,1),0.3,8),0.0005), 3.0, 1.5, 3.5),
 ('Lshape wall',     ST_GeomFromText('POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))'), 3.0, 1.5, 0),
 ('far odd',         ST_SnapToGrid(ST_MakeEnvelope(-199.9945,10.0015,-150.0005,10.5015,0),0.0005), 0.7, 2.05, 7.35);
CREATE TEMP TABLE raw AS
SELECT name, ST_Translate(ST_Extrude(ST_Force3D(ST_MakeValid(ST_SnapToGrid(geometry, 0.0005))), 0, 0,
     GREATEST(ROUND(COALESCE(height, 3.0)::numeric, 3)::float, 0.001)), 0, 0,
     (ROUND(COALESCE(pos_z, 0)::numeric / 0.0005, 0) * 0.0005 + ROUND(COALESCE(elevation, 0)::numeric, 3)
      - GREATEST(ROUND(COALESCE(height, 3.0)::numeric, 3), 0.001) / 2.0)::float) AS g
FROM m;
CREATE TEMP TABLE s AS
SELECT name, ST_MakeSolid(g) AS old_solid,
  -- (A) 10 進 4 桁の文字列を経由して、座標を 10 進の格子値に最も近い 2 進へ揃える
  ST_MakeSolid(ST_GeomFromText(ST_AsText(g, 4), ST_SRID(g))) AS text4_solid,
  -- (B) 面ごとに 4 引数の ST_SnapToGrid をかけて組み直す
  ST_MakeSolid((SELECT ST_GeomFromText('POLYHEDRALSURFACE Z ('||string_agg(substring(ST_AsText(
      ST_SnapToGrid(d.geom, ST_MakePoint(0,0,0,0), 0.0005, 0.0005, 0.0005, 0), 17) FROM 11),',' ORDER BY d.path)||')', ST_SRID(g))
   FROM ST_Dump(g) d)) AS face_snap_solid
FROM raw;
SELECT name, ST_ZMax(old_solid)::text old_zmax, ST_ZMax(text4_solid)::text text4_zmax, ST_ZMax(face_snap_solid)::text facesnap_zmax,
       ST_ZMin(text4_solid)::text text4_zmin, ST_XMin(old_solid)::text old_xmin, ST_XMin(text4_solid)::text text4_xmin, ST_XMin(face_snap_solid)::text fs_xmin
FROM s ORDER BY name;
SELECT name, ST_NumGeometries(old_solid) faces_old, ST_NumGeometries(text4_solid) faces_t4, ST_NumGeometries(face_snap_solid) faces_fs,
       ST_NPoints(old_solid) np_old, ST_NPoints(text4_solid) np_t4, ST_NPoints(face_snap_solid) np_fs,
       ST_IsClosed(text4_solid) closed_t4, ST_IsSolid(text4_solid) solid_t4, ST_IsClosed(face_snap_solid) closed_fs, ST_IsSolid(face_snap_solid) solid_fs,
       round(ST_Volume(old_solid)::numeric,12) vol_old, round(ST_Volume(text4_solid)::numeric,12) vol_t4, round(ST_Volume(face_snap_solid)::numeric,12) vol_fs,
       GeometryType(text4_solid) gt
FROM s ORDER BY name;
SELECT (SELECT ST_ZMax(old_solid) FROM s WHERE name LIKE 'beam%') = (SELECT ST_ZMax(old_solid) FROM s WHERE name LIKE 'slab%') AS old_tops_equal,
       (SELECT ST_ZMax(text4_solid) FROM s WHERE name LIKE 'beam%') = (SELECT ST_ZMax(text4_solid) FROM s WHERE name LIKE 'slab%') AS t4_tops_equal,
       (SELECT ST_ZMax(face_snap_solid) FROM s WHERE name LIKE 'beam%') = (SELECT ST_ZMax(face_snap_solid) FROM s WHERE name LIKE 'slab%') AS fs_tops_equal;
SELECT 'CG_3DIntersection beam x slab (t4)' AS op, ST_Volume(ST_MakeSolid(CG_3DIntersection(b.text4_solid, l.text4_solid))) AS vol
FROM s b, s l WHERE b.name LIKE 'beam%' AND l.name LIKE 'slab%';
SELECT 'CG_3DIntersection beam x overlapping box (t4)' AS op, ST_Volume(ST_MakeSolid(CG_3DIntersection(b.text4_solid, ST_MakeSolid(ST_Translate(b.text4_solid, 1,0,0))))) AS vol
FROM s b WHERE b.name LIKE 'beam%';
SELECT 'CG_3DDifference circle (t4)' AS op, ST_Volume(CG_3DDifference(c.text4_solid, ST_MakeSolid(ST_Translate(c.text4_solid, 0.1,0,0)))) AS vol
FROM s c WHERE c.name LIKE 'circle%';
SELECT 'CG_3DDifference L (t4)' AS op, ST_Volume(CG_3DDifference(c.text4_solid, ST_MakeSolid(ST_Translate(c.text4_solid, 0.5,0.5,0)))) AS vol
FROM s c WHERE c.name LIKE 'Lshape%';
-- face orientation preserved: compare face-by-face text at 17 digits after rounding
SELECT name, (SELECT bool_and(ST_OrderingEquals(ST_SnapToGrid(a.geom,0.000001), ST_SnapToGrid(b.geom,0.000001)))
  FROM ST_Dump(old_solid) a JOIN ST_Dump(text4_solid) b ON a.path=b.path) AS same_rings
FROM s ORDER BY name;
