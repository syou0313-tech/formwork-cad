-- ============================================================
-- AI Quantity Takeoff - Complete Database Schema
-- Updated: 2025-12-16 (Phase 3: Shape Integration + Storage RLS)
-- ============================================================

-- 1. プロジェクト管理テーブル
CREATE TABLE IF NOT EXISTS projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    description TEXT,
    status TEXT DEFAULT 'draft',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 2. 図面管理テーブル
CREATE TABLE IF NOT EXISTS drawings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    scale FLOAT DEFAULT 1.0,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 3. 注釈データテーブル (Fabric.js Objects)
CREATE TABLE IF NOT EXISTS annotations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    drawing_id UUID NOT NULL REFERENCES drawings(id) ON DELETE CASCADE,
    type TEXT,
    data JSONB NOT NULL,
    layer_name TEXT DEFAULT 'default',
    confidence FLOAT,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 4. 階層型積算項目テーブル (Phase 3: Shape columns added)
CREATE TABLE IF NOT EXISTS estimation_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    parent_id UUID REFERENCES estimation_items(id) ON DELETE CASCADE,
    code TEXT,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    quantity FLOAT DEFAULT 0.0,
    unit_price FLOAT DEFAULT 0.0,
    material_cost FLOAT DEFAULT 0.0,
    labor_cost FLOAT DEFAULT 0.0,
    expense_cost FLOAT DEFAULT 0.0,
    is_compound BOOLEAN DEFAULT FALSE,
    source_id UUID,
    is_locked BOOLEAN DEFAULT FALSE,
    shape_type TEXT,                    -- NEW: Type of shape (rectangle/polygon)
    shape_data JSONB,                   -- NEW: Shape coordinates data
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ============================================================
-- Phase 3: Add shape columns to existing table
-- (Safe to run multiple times - only adds if not exists)
-- ============================================================
DO $$ 
BEGIN
    -- Add shape_type column if it doesn't exist
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_name = 'estimation_items' 
        AND column_name = 'shape_type'
    ) THEN
        ALTER TABLE estimation_items ADD COLUMN shape_type TEXT;
    END IF;
    
    -- Add shape_data column if it doesn't exist
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_name = 'estimation_items' 
        AND column_name = 'shape_data'
    ) THEN
        ALTER TABLE estimation_items ADD COLUMN shape_data JSONB;
    END IF;
END $$;

-- Add comments for documentation
COMMENT ON COLUMN estimation_items.shape_type IS 'Type of shape: rectangle or polygon';
COMMENT ON COLUMN estimation_items.shape_data IS 'JSON data containing shape coordinates';

-- ============================================================
-- パフォーマンス最適化インデックス
-- ============================================================

-- Drawings テーブルのインデックス
CREATE INDEX IF NOT EXISTS idx_drawings_project_id ON drawings(project_id);

-- Annotations テーブルのインデックス
CREATE INDEX IF NOT EXISTS idx_annotations_drawing_id ON annotations(drawing_id);

-- Estimation Items テーブルのインデックス
CREATE INDEX IF NOT EXISTS idx_estimation_items_project_id ON estimation_items(project_id);
CREATE INDEX IF NOT EXISTS idx_estimation_items_parent_id ON estimation_items(parent_id);

-- ============================================================
-- Storage RLS Configuration (Development Mode)
-- Supabase Storageのアクセス制限を無効化
-- ============================================================
ALTER TABLE IF EXISTS storage.objects DISABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS storage.buckets DISABLE ROW LEVEL SECURITY;

-- 注意: 本番環境では以下のようにRLSを有効化し、適切なポリシーを設定してください
-- ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;
-- CREATE POLICY "Authenticated users can upload" ON storage.objects
--   FOR INSERT TO authenticated WITH CHECK (bucket_id = 'drawings');
-- CREATE POLICY "Public read access" ON storage.objects
--   FOR SELECT USING (bucket_id = 'drawings');

-- ============================================================
-- 確認クエリ (実行後に確認用)
-- ============================================================
-- estimation_itemsテーブルの全カラムを確認
-- SELECT column_name, data_type, is_nullable
-- FROM information_schema.columns 
-- WHERE table_name = 'estimation_items'
-- ORDER BY ordinal_position;
