-- Daika (Unit Price Analysis) Tables

-- 1. Cost Items (Master definition for Materials, Labor, Expenses)
CREATE TABLE IF NOT EXISTS cost_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(50) UNIQUE NOT NULL, -- e.g., 'M-CON-001'
    name VARCHAR(255) NOT NULL,       -- e.g., 'Concrete 24-18-20'
    unit VARCHAR(20) NOT NULL,        -- e.g., 'm3', 'h', 'set'
    category VARCHAR(50) NOT NULL,    -- 'material', 'labor', 'expense', 'compound'
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- 2. Cost Prices (Price history for items)
CREATE TABLE IF NOT EXISTS cost_prices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id UUID REFERENCES cost_items(id) ON DELETE CASCADE,
    price DECIMAL(15, 2) NOT NULL DEFAULT 0.00,
    currency VARCHAR(3) DEFAULT 'JPY',
    valid_from DATE NOT NULL DEFAULT CURRENT_DATE,
    valid_to DATE, -- NULL means indefinitely valid
    source VARCHAR(100), -- e.g., 'Kensetsu Bukka', 'Manual'
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 3. Daika Compositions (Hierarchical structure for compound items)
-- Defines that Item A consists of 0.5 of Item B and 2.0 of Item C
CREATE TABLE IF NOT EXISTS daika_compositions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_item_id UUID REFERENCES cost_items(id) ON DELETE CASCADE,
    child_item_id UUID REFERENCES cost_items(id) ON DELETE RESTRICT,
    quantity DECIMAL(12, 4) NOT NULL, -- Amount of child needed for 1 unit of parent
    formula VARCHAR(255), -- Optional formula string
    note TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(parent_item_id, child_item_id)
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_cost_items_code ON cost_items(code);
CREATE INDEX IF NOT EXISTS idx_cost_items_category ON cost_items(category);
CREATE INDEX IF NOT EXISTS idx_cost_prices_item_date ON cost_prices(item_id, valid_from);
CREATE INDEX IF NOT EXISTS idx_daika_parent ON daika_compositions(parent_item_id);

-- RLS Policies (Draft - Allow all for authenticated users for now)
ALTER TABLE cost_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE cost_prices ENABLE ROW LEVEL SECURITY;
ALTER TABLE daika_compositions ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Allow read access for authenticated users" ON cost_items FOR SELECT TO authenticated USING (true);
CREATE POLICY "Allow write access for authenticated users" ON cost_items FOR ALL TO authenticated USING (true);

CREATE POLICY "Allow read access for authenticated users" ON cost_prices FOR SELECT TO authenticated USING (true);
CREATE POLICY "Allow write access for authenticated users" ON cost_prices FOR ALL TO authenticated USING (true);

CREATE POLICY "Allow read access for authenticated users" ON daika_compositions FOR SELECT TO authenticated USING (true);
CREATE POLICY "Allow write access for authenticated users" ON daika_compositions FOR ALL TO authenticated USING (true);
