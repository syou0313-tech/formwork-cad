-- Add spatial_foundations and original_ai_data columns
-- Created: 2025-12-31
BEGIN;
-- 1. Create spatial_foundations table
CREATE TABLE IF NOT EXISTS spatial_foundations (
    id SERIAL PRIMARY KEY,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    geometry GEOMETRY(POLYGON, 4326) NOT NULL,
    width_mm FLOAT NOT NULL,
    depth_mm FLOAT NOT NULL,
    height_mm FLOAT NOT NULL,
    -- Thickness of footing
    foundation_type_name VARCHAR,
    net_geometry GEOMETRY(MULTIPOLYGON, 4326),
    gross_volume_m3 FLOAT,
    net_volume_m3 FLOAT,
    formwork_area_sqm FLOAT,
    floor VARCHAR,
    member_name VARCHAR,
    status VARCHAR DEFAULT 'detected',
    layer VARCHAR DEFAULT 'L0_FOUNDATION',
    original_ai_data JSONB,
    edited_by_user BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_spatial_foundations_project_id ON spatial_foundations(project_id);
CREATE INDEX IF NOT EXISTS idx_spatial_foundations_geometry ON spatial_foundations USING GIST(geometry);
-- 2. Add original_ai_data column to existing spatial tables if missing
DO $$ BEGIN -- spatial_columns
IF NOT EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_name = 'spatial_columns'
        AND column_name = 'original_ai_data'
) THEN
ALTER TABLE spatial_columns
ADD COLUMN original_ai_data JSONB;
END IF;
-- spatial_beams
IF NOT EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_name = 'spatial_beams'
        AND column_name = 'original_ai_data'
) THEN
ALTER TABLE spatial_beams
ADD COLUMN original_ai_data JSONB;
END IF;
-- spatial_walls
IF NOT EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_name = 'spatial_walls'
        AND column_name = 'original_ai_data'
) THEN
ALTER TABLE spatial_walls
ADD COLUMN original_ai_data JSONB;
END IF;
-- spatial_slabs
IF NOT EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_name = 'spatial_slabs'
        AND column_name = 'original_ai_data'
) THEN
ALTER TABLE spatial_slabs
ADD COLUMN original_ai_data JSONB;
END IF;
END $$;
COMMIT;