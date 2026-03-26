-- Check version and backend
SELECT postgis_full_version();
-- 1. Simple Solid Volume
SELECT 'Test 1: Simple Solid' as test;
SELECT ST_Volume(
        ST_MakeSolid(ST_MakeBox3D(ST_Point(0, 0, 0), ST_Point(1, 1, 1)))
    );
-- 2. Intersection Return Type
SELECT 'Test 2: Intersection Type' as test;
WITH b1 AS (
    SELECT ST_MakeSolid(ST_MakeBox3D(ST_Point(0, 0, 0), ST_Point(1, 1, 1))) as g
),
b2 AS (
    SELECT ST_MakeSolid(
            ST_MakeBox3D(ST_Point(0.5, 0.5, 0.5), ST_Point(1.5, 1.5, 1.5))
        ) as g
)
SELECT ST_GeometryType(ST_3DIntersection(b1.g, b2.g)) as type,
    ST_AsText(ST_3DIntersection(b1.g, b2.g)) as wkt
FROM b1,
    b2;
-- 3. Intersection Volume
SELECT 'Test 3: Intersection Volume' as test;
WITH b1 AS (
    SELECT ST_MakeSolid(ST_MakeBox3D(ST_Point(0, 0, 0), ST_Point(1, 1, 1))) as g
),
b2 AS (
    SELECT ST_MakeSolid(
            ST_MakeBox3D(ST_Point(0.5, 0.5, 0.5), ST_Point(1.5, 1.5, 1.5))
        ) as g
)
SELECT ST_Volume(ST_3DIntersection(b1.g, b2.g))
FROM b1,
    b2;