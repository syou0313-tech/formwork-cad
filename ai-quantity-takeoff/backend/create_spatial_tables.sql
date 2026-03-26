-- 空間データテーブル作成SQL
-- PostGIS拡張機能が有効であることを前提

-- 柱テーブル
CREATE TABLE IF NOT EXISTS spatial_columns (
    id SERIAL PRIMARY KEY,
    project_id VARCHAR NOT NULL,
    geometry GEOMETRY(POLYGON, 4326) NOT NULL,
    net_geometry GEOMETRY(MULTIPOLYGON, 4326),
    width_mm FLOAT NOT NULL,
    depth_mm FLOAT NOT NULL,
    height_mm FLOAT NOT NULL,
    column_type_name VARCHAR,
    gross_volume_m3 FLOAT,
    net_volume_m3 FLOAT,
    formwork_area_sqm FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_spatial_columns_geometry ON spatial_columns USING GIST (geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_columns_net_geometry ON spatial_columns USING GIST (net_geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_columns_project_id ON spatial_columns (project_id);

-- 梁テーブル
CREATE TABLE IF NOT EXISTS spatial_beams (
    id SERIAL PRIMARY KEY,
    project_id VARCHAR NOT NULL,
    geometry GEOMETRY(POLYGON, 4326) NOT NULL,
    net_geometry GEOMETRY(MULTIPOLYGON, 4326),
    width_mm FLOAT NOT NULL,
    height_mm FLOAT NOT NULL,
    length_mm FLOAT NOT NULL,
    beam_type_name VARCHAR,
    gross_volume_m3 FLOAT,
    net_volume_m3 FLOAT,
    formwork_area_sqm FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_spatial_beams_geometry ON spatial_beams USING GIST (geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_beams_net_geometry ON spatial_beams USING GIST (net_geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_beams_project_id ON spatial_beams (project_id);

-- 壁テーブル
CREATE TABLE IF NOT EXISTS spatial_walls (
    id SERIAL PRIMARY KEY,
    project_id VARCHAR NOT NULL,
    geometry GEOMETRY(POLYGON, 4326) NOT NULL,
    net_geometry GEOMETRY(MULTIPOLYGON, 4326),
    thickness_mm FLOAT NOT NULL,
    height_mm FLOAT NOT NULL,
    wall_type_name VARCHAR,
    gross_area_sqm FLOAT,
    net_area_sqm FLOAT,
    deduction_area_sqm FLOAT,
    gross_volume_m3 FLOAT,
    net_volume_m3 FLOAT,
    formwork_area_sqm FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_spatial_walls_geometry ON spatial_walls USING GIST (geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_walls_net_geometry ON spatial_walls USING GIST (net_geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_walls_project_id ON spatial_walls (project_id);

-- スラブテーブル
CREATE TABLE IF NOT EXISTS spatial_slabs (
    id SERIAL PRIMARY KEY,
    project_id VARCHAR NOT NULL,
    geometry GEOMETRY(POLYGON, 4326) NOT NULL,
    net_geometry GEOMETRY(MULTIPOLYGON, 4326),
    thickness_mm FLOAT NOT NULL,
    slab_type_name VARCHAR,
    gross_area_sqm FLOAT,
    net_area_sqm FLOAT,
    deduction_area_sqm FLOAT,
    gross_volume_m3 FLOAT,
    net_volume_m3 FLOAT,
    formwork_area_sqm FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_spatial_slabs_geometry ON spatial_slabs USING GIST (geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_slabs_net_geometry ON spatial_slabs USING GIST (net_geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_slabs_project_id ON spatial_slabs (project_id);
