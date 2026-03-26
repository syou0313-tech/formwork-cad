-- Add shape information columns to estimation_items table
ALTER TABLE estimation_items
ADD COLUMN IF NOT EXISTS shape_type TEXT,
ADD COLUMN IF NOT EXISTS shape_data JSONB;

-- Add comment for documentation
COMMENT ON COLUMN estimation_items.shape_type IS 'Type of shape: rectangle or polygon';
COMMENT ON COLUMN estimation_items.shape_data IS 'JSON data containing shape coordinates';
