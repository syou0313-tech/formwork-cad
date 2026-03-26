-- Fix missing columns in spatial tables
-- Run this to sync DB with SQLAlchemy models
-- 1. spatial_beams
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS layer VARCHAR DEFAULT 'L2_CONFIRMED';
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'confirmed';
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS confidence FLOAT;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS edited_by_user BOOLEAN DEFAULT FALSE;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS original_ai_data JSONB;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS net_geometry GEOMETRY(MULTIPOLYGON, 4326);
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS gross_volume_m3 FLOAT;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS net_volume_m3 FLOAT;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS formwork_area_sqm FLOAT;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS floor VARCHAR;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS floor_level_mm FLOAT;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS z_offset_mm FLOAT DEFAULT 0;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS start_grid_x VARCHAR;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS start_grid_y VARCHAR;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS end_grid_x VARCHAR;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS end_grid_y VARCHAR;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS member_name VARCHAR;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS source_drawing_id UUID;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS source_page INTEGER;
ALTER TABLE spatial_beams
ADD COLUMN IF NOT EXISTS source_drawing_type VARCHAR;
-- 2. spatial_walls
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS layer VARCHAR DEFAULT 'L2_CONFIRMED';
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'confirmed';
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS confidence FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS edited_by_user BOOLEAN DEFAULT FALSE;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS original_ai_data JSONB;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS net_geometry GEOMETRY(MULTIPOLYGON, 4326);
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS gross_area_sqm FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS deduction_area_sqm FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS net_area_sqm FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS gross_volume_m3 FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS net_volume_m3 FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS formwork_area_sqm FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS floor VARCHAR;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS floor_level_mm FLOAT;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS z_offset_mm FLOAT DEFAULT 0;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS start_grid_x VARCHAR;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS start_grid_y VARCHAR;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS end_grid_x VARCHAR;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS end_grid_y VARCHAR;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS member_name VARCHAR;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS source_drawing_id UUID;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS source_page INTEGER;
ALTER TABLE spatial_walls
ADD COLUMN IF NOT EXISTS source_drawing_type VARCHAR;
-- 3. spatial_slabs
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS layer VARCHAR DEFAULT 'L2_CONFIRMED';
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'confirmed';
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS confidence FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS edited_by_user BOOLEAN DEFAULT FALSE;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS original_ai_data JSONB;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS net_geometry GEOMETRY(MULTIPOLYGON, 4326);
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS gross_area_sqm FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS deduction_area_sqm FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS net_area_sqm FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS gross_volume_m3 FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS net_volume_m3 FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS formwork_area_sqm FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS floor VARCHAR;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS floor_level_mm FLOAT;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS z_offset_mm FLOAT DEFAULT 0;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS grid_x_from VARCHAR;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS grid_x_to VARCHAR;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS grid_y_from VARCHAR;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS grid_y_to VARCHAR;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS member_name VARCHAR;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS source_drawing_id UUID;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS source_page INTEGER;
ALTER TABLE spatial_slabs
ADD COLUMN IF NOT EXISTS source_drawing_type VARCHAR;
-- 4. spatial_columns (Check missing ones just in case)
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS layer VARCHAR DEFAULT 'L2_CONFIRMED';
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'confirmed';
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS confidence FLOAT;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS edited_by_user BOOLEAN DEFAULT FALSE;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS original_ai_data JSONB;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS net_geometry GEOMETRY(MULTIPOLYGON, 4326);
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS gross_volume_m3 FLOAT;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS net_volume_m3 FLOAT;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS formwork_area_sqm FLOAT;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS floor VARCHAR;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS floor_level_mm FLOAT;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS z_offset_mm FLOAT DEFAULT 0;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS grid_x VARCHAR;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS grid_y VARCHAR;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS offset_x_mm FLOAT DEFAULT 0;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS offset_y_mm FLOAT DEFAULT 0;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS member_name VARCHAR;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS source_drawing_id UUID;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS source_page INTEGER;
ALTER TABLE spatial_columns
ADD COLUMN IF NOT EXISTS source_drawing_type VARCHAR;