\pset footer off
CREATE TEMP TABLE r AS SELECT ST_Translate(ST_Extrude(ST_Force3D(ST_MakeEnvelope(0,-0.15,4,0.15,0)),0,0,0.7),0,0,-0.6) g;
SELECT ST_IsSolid(ST_MakeSolid(g)) old_flag, ST_IsSolid(ST_MakeSolid(ST_GeomFromText(ST_AsText(g,4)))) t4_flag,
       ST_AsText(ST_MakeSolid(g),17) = ST_AsText(ST_MakeSolid(g),17) AS same_text FROM r;
SELECT a.path, ST_AsText(a.geom, 17) AS old_face, ST_AsText(b.geom, 17) AS t4_face
FROM r, ST_Dump(g) a JOIN ST_Dump(ST_GeomFromText(ST_AsText((SELECT g FROM r),4))) b ON a.path=b.path;
