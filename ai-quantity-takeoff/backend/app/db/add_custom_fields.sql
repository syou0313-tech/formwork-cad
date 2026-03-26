-- ============================================================
-- Custom Fields Migration
-- プロジェクトインスタンスにカスタムフィールドを追加
-- マスターデータは「基本の貯蔵庫」として、修正は1プロジェクト内のみ
-- ============================================================

-- 柱インスタンスにカスタムフィールドを追加
ALTER TABLE project_columns 
ADD COLUMN IF NOT EXISTS custom_width_mm INTEGER,
ADD COLUMN IF NOT EXISTS custom_depth_mm INTEGER,
ADD COLUMN IF NOT EXISTS custom_reinforcement TEXT,
ADD COLUMN IF NOT EXISTS custom_unit_price FLOAT;

-- 梁インスタンスにカスタムフィールドを追加
ALTER TABLE project_beams
ADD COLUMN IF NOT EXISTS custom_width_mm INTEGER,
ADD COLUMN IF NOT EXISTS custom_height_mm INTEGER,
ADD COLUMN IF NOT EXISTS custom_reinforcement TEXT,
ADD COLUMN IF NOT EXISTS custom_unit_price FLOAT;

-- 壁インスタンスにカスタムフィールドを追加
ALTER TABLE project_walls
ADD COLUMN IF NOT EXISTS custom_thickness_mm INTEGER,
ADD COLUMN IF NOT EXISTS custom_reinforcement TEXT,
ADD COLUMN IF NOT EXISTS custom_unit_price FLOAT;

-- スラブインスタンスにカスタムフィールドを追加
ALTER TABLE project_slabs
ADD COLUMN IF NOT EXISTS custom_thickness_mm INTEGER,
ADD COLUMN IF NOT EXISTS custom_reinforcement TEXT,
ADD COLUMN IF NOT EXISTS custom_unit_price FLOAT;

-- コメント追加
COMMENT ON COLUMN project_columns.custom_width_mm IS 'プロジェクト固有の幅（NULL = マスターの値を使用）';
COMMENT ON COLUMN project_columns.custom_depth_mm IS 'プロジェクト固有の奥行（NULL = マスターの値を使用）';
COMMENT ON COLUMN project_columns.custom_reinforcement IS 'プロジェクト固有の配筋（NULL = マスターの値を使用）';
COMMENT ON COLUMN project_columns.custom_unit_price IS 'プロジェクト固有の単価（NULL = マスターの値を使用）';

COMMENT ON COLUMN project_beams.custom_width_mm IS 'プロジェクト固有の幅（NULL = マスターの値を使用）';
COMMENT ON COLUMN project_beams.custom_height_mm IS 'プロジェクト固有の高さ（NULL = マスターの値を使用）';

COMMENT ON COLUMN project_walls.custom_thickness_mm IS 'プロジェクト固有の厚さ（NULL = マスターの値を使用）';

COMMENT ON COLUMN project_slabs.custom_thickness_mm IS 'プロジェクト固有の厚さ（NULL = マスターの値を使用）';
