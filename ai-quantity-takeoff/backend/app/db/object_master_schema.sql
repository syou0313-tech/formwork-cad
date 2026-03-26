-- ============================================================
-- Object-Based Estimation System - Master Data Schema
-- Phase 1: Object Master Data Tables
-- ============================================================

-- 1. 柱マスター
CREATE TABLE IF NOT EXISTS column_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,           -- "C1", "C2", etc.
    width_mm INTEGER NOT NULL,            -- 600
    depth_mm INTEGER NOT NULL,            -- 600
    reinforcement TEXT,                   -- "12-D19"
    unit_price FLOAT DEFAULT 0.0,         -- 単価
    description TEXT,                     -- 説明
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 2. 梁マスター
CREATE TABLE IF NOT EXISTS beam_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,           -- "G1", "G2", etc.
    width_mm INTEGER NOT NULL,            -- 300
    height_mm INTEGER NOT NULL,           -- 600
    reinforcement TEXT,                   -- "4-D19 + 4-D19"
    unit_price FLOAT DEFAULT 0.0,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 3. 壁マスター
CREATE TABLE IF NOT EXISTS wall_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,           -- "耐震壁", "間仕切り壁", etc.
    thickness_mm INTEGER NOT NULL,        -- 180
    reinforcement TEXT,                   -- "D13@200"
    unit_price FLOAT DEFAULT 0.0,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 4. スラブマスター
CREATE TABLE IF NOT EXISTS slab_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,           -- "1階床スラブ", "屋上スラブ", etc.
    thickness_mm INTEGER NOT NULL,        -- 150
    reinforcement TEXT,                   -- "D13@200 複配筋"
    unit_price FLOAT DEFAULT 0.0,
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ============================================================
-- Phase 1: Project Object Instance Tables
-- ============================================================

-- 5. プロジェクト内の柱インスタンス
CREATE TABLE IF NOT EXISTS project_columns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    column_type_id UUID REFERENCES column_types(id),
    name TEXT,                            -- インスタンス名（オプション）
    position JSONB NOT NULL,              -- {"x": 100, "y": 100}
    height_m FLOAT NOT NULL,              -- 3.0
    confidence FLOAT,                     -- AI認識の信頼度 (0.0-1.0)
    created_by TEXT DEFAULT 'USER',       -- "AI" or "USER"
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 6. プロジェクト内の梁インスタンス
CREATE TABLE IF NOT EXISTS project_beams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    beam_type_id UUID REFERENCES beam_types(id),
    name TEXT,
    start_point JSONB NOT NULL,           -- {"x": 100, "y": 100}
    end_point JSONB NOT NULL,             -- {"x": 900, "y": 100}
    confidence FLOAT,
    created_by TEXT DEFAULT 'USER',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 7. プロジェクト内の壁インスタンス
CREATE TABLE IF NOT EXISTS project_walls (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    wall_type_id UUID REFERENCES wall_types(id),
    name TEXT,
    polygon_vertices JSONB NOT NULL,      -- [{"x": 100, "y": 100}, ...]
    height_m FLOAT NOT NULL,
    confidence FLOAT,
    created_by TEXT DEFAULT 'USER',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 8. プロジェクト内のスラブインスタンス
CREATE TABLE IF NOT EXISTS project_slabs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    slab_type_id UUID REFERENCES slab_types(id),
    name TEXT,
    polygon_vertices JSONB NOT NULL,
    confidence FLOAT,
    created_by TEXT DEFAULT 'USER',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- ============================================================
-- Indexes for Performance
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_project_columns_project_id ON project_columns(project_id);
CREATE INDEX IF NOT EXISTS idx_project_columns_type_id ON project_columns(column_type_id);

CREATE INDEX IF NOT EXISTS idx_project_beams_project_id ON project_beams(project_id);
CREATE INDEX IF NOT EXISTS idx_project_beams_type_id ON project_beams(beam_type_id);

CREATE INDEX IF NOT EXISTS idx_project_walls_project_id ON project_walls(project_id);
CREATE INDEX IF NOT EXISTS idx_project_walls_type_id ON project_walls(wall_type_id);

CREATE INDEX IF NOT EXISTS idx_project_slabs_project_id ON project_slabs(project_id);
CREATE INDEX IF NOT EXISTS idx_project_slabs_type_id ON project_slabs(slab_type_id);

-- ============================================================
-- Initial Master Data (Sample)
-- ============================================================

-- 柱マスター初期データ
INSERT INTO column_types (name, width_mm, depth_mm, reinforcement, unit_price, description)
VALUES 
    ('C1', 600, 600, '12-D19', 6200.0, '標準柱 600x600'),
    ('C2', 700, 700, '16-D19', 7500.0, '大柱 700x700'),
    ('C3', 500, 500, '8-D19', 5000.0, '小柱 500x500')
ON CONFLICT (name) DO NOTHING;

-- 梁マスター初期データ
INSERT INTO beam_types (name, width_mm, height_mm, reinforcement, unit_price, description)
VALUES 
    ('G1', 300, 600, '4-D19 + 4-D19', 5800.0, '標準梁 300x600'),
    ('G2', 400, 700, '6-D19 + 6-D19', 7200.0, '大梁 400x700'),
    ('G3', 250, 500, '3-D19 + 3-D19', 4500.0, '小梁 250x500')
ON CONFLICT (name) DO NOTHING;

-- 壁マスター初期データ
INSERT INTO wall_types (name, thickness_mm, reinforcement, unit_price, description)
VALUES 
    ('耐震壁', 180, 'D13@200 複配筋', 5500.0, 'RC耐震壁 180mm'),
    ('間仕切り壁', 120, 'D10@250 単配筋', 4000.0, 'RC間仕切り壁 120mm'),
    ('外壁', 200, 'D13@150 複配筋', 6000.0, 'RC外壁 200mm')
ON CONFLICT (name) DO NOTHING;

-- スラブマスター初期データ
INSERT INTO slab_types (name, thickness_mm, reinforcement, unit_price, description)
VALUES 
    ('1階床スラブ', 150, 'D13@200 複配筋', 4800.0, '標準床スラブ 150mm'),
    ('屋上スラブ', 180, 'D13@150 複配筋', 5200.0, '屋上スラブ 180mm'),
    ('バルコニースラブ', 120, 'D10@200 複配筋', 4200.0, 'バルコニースラブ 120mm')
ON CONFLICT (name) DO NOTHING;

-- ============================================================
-- Comments for Documentation
-- ============================================================

COMMENT ON TABLE column_types IS '柱マスターデータ';
COMMENT ON TABLE beam_types IS '梁マスターデータ';
COMMENT ON TABLE wall_types IS '壁マスターデータ';
COMMENT ON TABLE slab_types IS 'スラブマスターデータ';

COMMENT ON TABLE project_columns IS 'プロジェクト内の柱インスタンス';
COMMENT ON TABLE project_beams IS 'プロジェクト内の梁インスタンス';
COMMENT ON TABLE project_walls IS 'プロジェクト内の壁インスタンス';
COMMENT ON TABLE project_slabs IS 'プロジェクト内のスラブインスタンス';

COMMENT ON COLUMN project_columns.confidence IS 'AI認識の信頼度 (0.0-1.0)';
COMMENT ON COLUMN project_columns.created_by IS 'AI自動認識 or ユーザー手動作成';
