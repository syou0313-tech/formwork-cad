-- ============================================================
-- Atomic ERP: Robustness Hardening Triggers
-- ============================================================
-- Function: Calculate Geometry Metrics (Volume, Area) automatically
-- Relying on PostGIS/SFCGAL for mathematical truth.
CREATE OR REPLACE FUNCTION calculate_geometry_metrics() RETURNS TRIGGER AS $$ BEGIN -- Only recalculate if geometry has changed
    IF (TG_OP = 'INSERT')
    OR (
        OLD.geometry IS DISTINCT
        FROM NEW.geometry
    ) THEN -- 1. Solid Volume (m3) -> Uses SFCGAL ST_Volume
    -- Assuming solid_geometry is a POLYHEDRALSURFACEZ
    IF NEW.solid_geometry IS NOT NULL THEN NEW.solid_volume := ST_Volume(NEW.solid_geometry);
NEW.concrete_volume := NEW.solid_volume;
-- Basic volume
END IF;
-- 2. Formwork Area (m2) -> Uses SFCGAL ST_3DArea (Approximation for now)
-- In reality, we need complex logic to deduct touching faces.
-- For DB hardening, we start with the gross surface area.
IF NEW.geometry IS NOT NULL THEN -- ST_Area for Polygon (2D) or ST_3DArea for 3D
NEW.formwork_area := ST_Area(NEW.geometry);
END IF;
-- Mark for Application-level advanced calculation (deductions)
-- We can't do full adjacency checks easily in a Trigger without performance hit,
-- so we set a flag or rely on the "gross" values being correct.
END IF;
RETURN NEW;
END;
$$ LANGUAGE plpgsql;
-- Trigger: Geometry Metrics on Member
DROP TRIGGER IF EXISTS trg_calculate_member_metrics ON members;
CREATE TRIGGER trg_calculate_member_metrics BEFORE
INSERT
    OR
UPDATE OF geometry,
    solid_geometry ON members FOR EACH ROW EXECUTE FUNCTION calculate_geometry_metrics();
-- Function: Enforce Hierarchy (Child on same Floor as Parent)
CREATE OR REPLACE FUNCTION enforce_member_hierarchy() RETURNS TRIGGER AS $$
DECLARE parent_floor_id UUID;
BEGIN IF NEW.parent_member_id IS NOT NULL THEN
SELECT floor_id INTO parent_floor_id
FROM members
WHERE id = NEW.parent_member_id;
IF parent_floor_id IS NOT NULL
AND NEW.floor_id != parent_floor_id THEN RAISE EXCEPTION 'Integrity Violation: Child member must be on the same floor as its parent. Child Floor: %, Parent Floor: %',
NEW.floor_id,
parent_floor_id;
END IF;
END IF;
RETURN NEW;
END;
$$ LANGUAGE plpgsql;
-- Trigger: Hierarchy Enforcement
DROP TRIGGER IF EXISTS trg_enforce_member_hierarchy ON members;
CREATE TRIGGER trg_enforce_member_hierarchy BEFORE
INSERT
    OR
UPDATE OF floor_id,
    parent_member_id ON members FOR EACH ROW EXECUTE FUNCTION enforce_member_hierarchy();
-- Function: Sync Position from Grid (Parametric Behavior)
-- Computes pos_x / pos_y based on grid_id_x/y and offset_x/y
CREATE OR REPLACE FUNCTION sync_member_position() RETURNS TRIGGER AS $$
DECLARE grid_x_coord FLOAT;
grid_y_coord FLOAT;
BEGIN -- Resolve X Coordinate
IF NEW.grid_id_x IS NOT NULL THEN
SELECT coordinate INTO grid_x_coord
FROM grids
WHERE id = NEW.grid_id_x;
NEW.pos_x := COALESCE(grid_x_coord, 0) + COALESCE(NEW.offset_x, 0);
ELSE -- If no grid, allow absolute pos_x (or enforce error if we want Strict Parametric)
-- For now, we trust offset_x IS the position if no grid.
-- But to correspond with schema change "pos_x is ReadOnly", we should decide.
-- Let's assume if grid is missing, pos_x is manual.
NULL;
END IF;
-- Resolve Y Coordinate
IF NEW.grid_id_y IS NOT NULL THEN
SELECT coordinate INTO grid_y_coord
FROM grids
WHERE id = NEW.grid_id_y;
NEW.pos_y := COALESCE(grid_y_coord, 0) + COALESCE(NEW.offset_y, 0);
END IF;
RETURN NEW;
END;
$$ LANGUAGE plpgsql;
-- Trigger: Sync Position on Member
DROP TRIGGER IF EXISTS trg_sync_member_position ON members;
CREATE TRIGGER trg_sync_member_position BEFORE
INSERT
    OR
UPDATE OF grid_id_x,
    grid_id_y,
    offset_x,
    offset_y ON members FOR EACH ROW EXECUTE FUNCTION sync_member_position();
-- Function: Cascade Grid Moves
-- When a Grid moves, update all linked Members
CREATE OR REPLACE FUNCTION cascade_grid_move() RETURNS TRIGGER AS $$ BEGIN IF OLD.coordinate IS DISTINCT
FROM NEW.coordinate THEN -- Update Members blocked on X axis
UPDATE members
SET pos_x = NEW.coordinate + COALESCE(offset_x, 0)
WHERE grid_id_x = NEW.id;
-- Update Members blocked on Y axis
UPDATE members
SET pos_y = NEW.coordinate + COALESCE(offset_y, 0)
WHERE grid_id_y = NEW.id;
END IF;
RETURN NEW;
END;
$$ LANGUAGE plpgsql;
-- Trigger: Cascade Grid Updates
DROP TRIGGER IF EXISTS trg_cascade_grid_move ON grids;
CREATE TRIGGER trg_cascade_grid_move
AFTER
UPDATE OF coordinate ON grids FOR EACH ROW EXECUTE FUNCTION cascade_grid_move();