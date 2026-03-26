INSERT INTO projects (id, name, created_at, updated_at)
VALUES (
        '00000000-0000-0000-0000-000000000001',
        'Graph Test Project',
        NOW(),
        NOW()
    ) ON CONFLICT (id) DO NOTHING;
-- Clear existing spatial data for this project to avoid dupes
DELETE FROM spatial_columns
WHERE project_id = '00000000-0000-0000-0000-000000000001';
DELETE FROM spatial_beams
WHERE project_id = '00000000-0000-0000-0000-000000000001';
DELETE FROM spatial_walls
WHERE project_id = '00000000-0000-0000-0000-000000000001';
-- Insert Columns (5m grid, 3x3)
INSERT INTO spatial_columns (
        id,
        project_id,
        floor,
        layer,
        type,
        width,
        depth,
        height,
        position,
        rotation,
        properties,
        confidence
    )
VALUES (
        gen_random_uuid(),
        '00000000-0000-0000-0000-000000000001',
        '2F',
        'L2_CONFIRMED',
        'column',
        0.6,
        0.6,
        3.5,
        '{"0", "0", "0"}',
        '{"0", "0", "0"}',
        '{}',
        1.0
    ),
    (
        gen_random_uuid(),
        '00000000-0000-0000-0000-000000000001',
        '2F',
        'L2_CONFIRMED',
        'column',
        0.6,
        0.6,
        3.5,
        '{"5", "0", "0"}',
        '{"0", "0", "0"}',
        '{}',
        1.0
    ),
    (
        gen_random_uuid(),
        '00000000-0000-0000-0000-000000000001',
        '2F',
        'L2_CONFIRMED',
        'column',
        0.6,
        0.6,
        3.5,
        '{"10", "0", "0"}',
        '{"0", "0", "0"}',
        '{}',
        1.0
    ),
    (
        gen_random_uuid(),
        '00000000-0000-0000-0000-000000000001',
        '2F',
        'L2_CONFIRMED',
        'column',
        0.6,
        0.6,
        3.5,
        '{"0", "0", "5"}',
        '{"0", "0", "0"}',
        '{}',
        1.0
    ),
    (
        gen_random_uuid(),
        '00000000-0000-0000-0000-000000000001',
        '2F',
        'L2_CONFIRMED',
        'column',
        0.6,
        0.6,
        3.5,
        '{"5", "0", "5"}',
        '{"0", "0", "0"}',
        '{}',
        1.0
    ),
    (
        gen_random_uuid(),
        '00000000-0000-0000-0000-000000000001',
        '2F',
        'L2_CONFIRMED',
        'column',
        0.6,
        0.6,
        3.5,
        '{"10", "0", "5"}',
        '{"0", "0", "0"}',
        '{}',
        1.0
    );
-- Insert Beam (Connecting (0,0) to (5,0))
-- Note: 'position' for beam is center or start? Schema says start/end might be separate or position is generic. 
-- Schema typically has start_point/end_point or similar, but let's check what 'spatial_beams' table expects.
-- Checking 'app.models.spatial' previously showed 'start_point', 'end_point'.
-- Wait, I don't see 'start_point' in the previous View File of main.py, but I know the model.
-- Let's guess simple logical columns first or check schema. 
-- Actually, the 'SpatialBeam' usually has 'start' and 'end' arrays.
-- Correcting to generic JSONB or Arrays if that's how it's stored.
-- The code uses SQLAlchemy JSON or ARRAY(Float).
-- Let's use a safe assumption or check the schema first.
-- Actually, just running a python script with SQLAlchemy is safer than raw SQL blindly.