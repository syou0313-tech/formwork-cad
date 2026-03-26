-- Material Master (材料マスタ)
CREATE TABLE IF NOT EXISTS material_masters (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT UNIQUE NOT NULL, -- e.g. M-001
    name TEXT NOT NULL,        -- e.g. Concrete Type A
    unit TEXT NOT NULL,        -- e.g. m3, m2
    default_price NUMERIC(12, 2) DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Labor Master (労務マスタ)
CREATE TABLE IF NOT EXISTS labor_masters (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT UNIQUE NOT NULL, -- e.g. L-001
    name TEXT NOT NULL,        -- e.g. Carpenter
    unit TEXT NOT NULL,        -- e.g. person-day
    default_rate NUMERIC(12, 2) DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Daika Table (代価表ヘッダ)
CREATE TABLE IF NOT EXISTS daika_tables (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID REFERENCES projects(id) ON DELETE CASCADE, -- Optional: Global if null
    code TEXT NOT NULL,
    name TEXT NOT NULL, -- e.g. Foundation Concrete Casting
    unit TEXT NOT NULL, -- e.g. m3
    total_price NUMERIC(12, 2) DEFAULT 0, -- Calculated Cache
    is_template BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Daika Details (Materials)
CREATE TABLE IF NOT EXISTS daika_materials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    daika_id UUID REFERENCES daika_tables(id) ON DELETE CASCADE,
    material_id UUID REFERENCES material_masters(id),
    quantity NUMERIC(10, 4) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
);

-- Daika Details (Labor)
CREATE TABLE IF NOT EXISTS daika_labor (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    daika_id UUID REFERENCES daika_tables(id) ON DELETE CASCADE,
    labor_id UUID REFERENCES labor_masters(id),
    quantity NUMERIC(10, 4) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
);

-- Enable RLS
ALTER TABLE material_masters ENABLE ROW LEVEL SECURITY;
ALTER TABLE labor_masters ENABLE ROW LEVEL SECURITY;
ALTER TABLE daika_tables ENABLE ROW LEVEL SECURITY;
ALTER TABLE daika_materials ENABLE ROW LEVEL SECURITY;
ALTER TABLE daika_labor ENABLE ROW LEVEL SECURITY;

-- Public read access for now (Secure this later)
CREATE POLICY "Public Read Materials" ON material_masters FOR SELECT USING (true);
CREATE POLICY "Public Read Labor" ON labor_masters FOR SELECT USING (true);
CREATE POLICY "Public Read Daika" ON daika_tables FOR SELECT USING (true);
