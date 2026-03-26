-- Antigravity Fortification Logic (Trigger Version)
-- Titan Strategy Phase 1: Database Sovereignty
-- 1. Enable SFCGAL explicitly
CREATE EXTENSION IF NOT EXISTS postgis_sfcgal CASCADE;
-- 2. Add Columns (Regular Columns)
-- We use standard columns updated by Trigger because SFCGAL functions might not be IMMUTABLE.
ALTER TABLE members
ADD COLUMN IF NOT EXISTS concrete_volume float8;
ALTER TABLE members
ADD COLUMN IF NOT EXISTS solid_volume float8;
-- formwork_area_sfcgal might exist, ensure it is float8
ALTER TABLE members
ADD COLUMN IF NOT EXISTS formwork_area_sfcgal float8;
-- 3. Define Maintenance Function
CREATE OR REPLACE FUNCTION maintain_geometry_properties() RETURNS trigger AS $$ BEGIN -- A) Validation (Gatekeeper) & Solid Volume
    IF NEW.solid_geometry IS NOT NULL
    AND NOT ST_IsEmpty(NEW.solid_geometry) THEN -- Validation
    IF NOT ST_IsSolid(NEW.solid_geometry) THEN RAISE WARNING 'Invalid Solid Geometry detected (ID: %). ST_IsSolid=False.',
    NEW.id;
END IF;
-- Calculation
BEGIN NEW.solid_volume := ST_Volume(NEW.solid_geometry);
EXCEPTION
WHEN OTHERS THEN RAISE WARNING 'ST_Volume failed for Solid (ID: %): %',
NEW.id,
SQLERRM;
NEW.solid_volume := 0;
END;
ELSE NEW.solid_volume := 0;
END IF;
-- B) Net Geometry Logic (Concrete Volume & Area)
IF NEW.net_geometry IS NOT NULL
AND NOT ST_IsEmpty(NEW.net_geometry) THEN -- Calculation
BEGIN NEW.concrete_volume := ST_Volume(NEW.net_geometry);
EXCEPTION
WHEN OTHERS THEN RAISE WARNING 'ST_Volume failed for Net (ID: %): %',
NEW.id,
SQLERRM;
NEW.concrete_volume := 0;
END;
BEGIN NEW.formwork_area_sfcgal := ST_3DArea(NEW.net_geometry);
EXCEPTION
WHEN OTHERS THEN RAISE WARNING 'ST_3DArea failed for Net (ID: %): %',
NEW.id,
SQLERRM;
NEW.formwork_area_sfcgal := 0;
END;
ELSE NEW.concrete_volume := 0;
NEW.formwork_area_sfcgal := 0;
END IF;
RETURN NEW;
END;
$$ LANGUAGE plpgsql;
-- 4. Attach Trigger
DROP TRIGGER IF EXISTS trg_maintain_props ON members;
CREATE TRIGGER trg_maintain_props BEFORE
INSERT
    OR
UPDATE ON members FOR EACH ROW EXECUTE FUNCTION maintain_geometry_properties();
-- 5. Force Update on Existing Rows to Populate Columns
-- Only update if columns are null to avoid massive churn if not needed, 
-- but here we want to populate valid values.
UPDATE members
SET id = id
WHERE solid_volume IS NULL
    OR concrete_volume IS NULL;