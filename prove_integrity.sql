-- Mathematical Integrity Proof (Synthetic Test Case)
-- Demonstrates correctness of priority-based subtraction logic using PostGIS.
-- 1. Setup Test Bed (Temporary Table)
DROP TABLE IF EXISTS _test_members;
CREATE TEMP TABLE _test_members (
    id SERIAL PRIMARY KEY,
    type VARCHAR(10),
    priority INTEGER,
    geometry_geom GEOMETRY
);
-- 2. Insert Conflicting Geometries
-- Case: Column (Priority 10) vs Beam (Priority 30)
-- Column: 1x1x3 at (0,0,0)
-- Beam: 1.5x1x0.5 at (0.5,0,2) -> Overlaps Column
INSERT INTO _test_members (type, priority, geometry_geom)
VALUES (
        'COLUMN',
        10,
        ST_MakeSolid(
            ST_Extrude(
                ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'),
                0,
                0,
                3
            )
        )
    ),
    (
        'BEAM',
        30,
        ST_MakeSolid(
            ST_Extrude(
                ST_GeomFromText('POLYGON((0.5 0, 2 0, 2 1, 0.5 1, 0.5 0))'),
                0,
                2,
                2.5
            )
        )
    );
-- 3. Detect RAW Overlaps (The Problem)
SELECT 'RAW OVERLAP DETECTION' as step;
SELECT a.type as type_a,
    a.priority as pri_a,
    b.type as type_b,
    b.priority as pri_b,
    ST_Volume(
        ST_3DIntersection(a.geometry_geom, b.geometry_geom)
    ) as raw_overlap_m3
FROM _test_members a,
    _test_members b
WHERE a.priority < b.priority
    AND ST_3DIntersects(a.geometry_geom, b.geometry_geom);
-- 4. Execute Resolution Logic (The Solution)
-- Winner (High Priority) stays intact.
-- Loser (Low Priority) = Loser - Winner.
-- Verify that Intersection(Winner, New_Loser) is EMPTY.
SELECT 'VERIFICATION RESULT' as step;
WITH analysis AS (
    SELECT a.type as winner_type,
        b.type as loser_type,
        a.geometry_geom as winner_geom,
        ST_3DDifference(b.geometry_geom, a.geometry_geom) as loser_net_geom
    FROM _test_members a,
        _test_members b
    WHERE a.priority < b.priority
)
SELECT winner_type || ' cuts ' || loser_type as "Interaction",
    ST_Volume(ST_3DIntersection(winner_geom, loser_net_geom)) as "Residue(m3)",
    CASE
        WHEN ST_Volume(ST_3DIntersection(winner_geom, loser_net_geom)) < 0.000001 THEN 'PASS'
        ELSE 'FAIL'
    END as "Verdict"
FROM analysis;