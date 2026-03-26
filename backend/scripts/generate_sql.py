import sys
import uuid
import json
import math
import re
import os
from pathlib import Path

# No DB imports needed!
# from src.db.models ...

OUTPUT_SQL = "seed_perfect.sql"
if len(sys.argv) > 1:
    JSON_PATH = Path(sys.argv[1])
else:
    # Use relative path assuming running from formwork-cad root in docker or local
    # But this script is intended to run inside Sync/Local python, reading the precise json file.
    # Keep it simple: Assume running from backend/scripts or similar.
    # Let's say we pass the absolute path to json.
    pass

# Hardcode for safety in this specific context if arg not provided
# Assuming we run this via docker exec or locally.
# Let's use /app path if running in docker.
JSON_PATH = Path("/app/backend/detected_structure_perfect.json")

def escape_sql(val):
    if val is None: return "NULL"
    if isinstance(val, str):
        escaped = val.replace("'", "''")
        return f"'{escaped}'"
    return str(val)

def generate_sql():
    print(f"-- Generated SQL for {JSON_PATH}")
    if not JSON_PATH.exists():
        print(f"-- ERROR: {JSON_PATH} not found")
        return

    with open(JSON_PATH, "r", encoding="utf-8") as f:
        all_floors_data = json.load(f)

    sql_lines = []
    
    # 1. User & Org
    # Using specific UUIDs to enable idempotency or lookups if needed, but for now random new ones or fixed ones.
    # Let's assume admin user might exist.
    # Simplest way: INSERT ON CONFLICT DO NOTHING
    
    # Needs crypto? No, just hardcode hash for 'password'
    # logical implementation of get_password_hash("password")
    hashed_pw = "$2b$12$EixZaYVK1fsbw1ZfbX3OXePaWxn96p36WQoeG6Lruj3vjPGga31lW" 
    
    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    
    # We can try to look up existing admin user, but without DB access we can't.
    # So, we insert a NEW user with a specific email 'admin_perfect_e2e@example.com' to avoid conflict?
    # Or just ignore conflicts on email.
    
    # Actually, E2E uses 'test_e2e@example.com'. Scenarios.spec.ts uses it.
    # Let's ensure THAT user exists.
    
    # Organization
    sql_lines.append(f"""
    INSERT INTO organizations (id, name, slug) 
    VALUES ('{org_id}', 'Perfect Org', 'perfect-org') 
    ON CONFLICT DO NOTHING;
    """)
    
    # User
    # We need to know the Org ID if we inserted it, or fetch it.
    # Pure SQL approach: Common Table Expression or subquery.
    
    sql_lines.append(f"""
    DO $$
    DECLARE
        v_org_id UUID;
        v_user_id UUID;
    BEGIN
        SELECT id INTO v_org_id FROM organizations WHERE slug = 'perfect-org';
        IF v_org_id IS NULL THEN
            v_org_id := '{org_id}';
            INSERT INTO organizations (id, name, slug) VALUES (v_org_id, 'Perfect Org', 'perfect-org');
        END IF;

        INSERT INTO users (id, email, hashed_password, full_name, organization_id, is_active, role)
        VALUES ('{user_id}', 'test_e2e@example.com', '{hashed_pw}', 'E2E Test User', v_org_id, true, 'admin')
        ON CONFLICT (email) DO NOTHING;
    END $$;
    """)

    # 2. Project
    project_id = str(uuid.uuid4())
    proj_name = f"新栄1丁目 (AI Analysis) {str(uuid.uuid4())[:8]}" # Shorten for readability
    
    sql_lines.append(f"""
    INSERT INTO projects (id, name, organization_id, created_by, description)
    SELECT '{project_id}', '{proj_name}', organization_id, id, 'Perfect E2E Data'
    FROM users WHERE email = 'test_e2e@example.com';
    """)

    # 3. Floors & Data
    # We need to calculate Grids first to link them.
    
    for floor_name, floor_data in all_floors_data.items():
        scale_mm = floor_data.get("scale_mm_per_pixel", 35.285)
        meter_per_pixel = scale_mm / 1000.0
        
        grids_data = floor_data.get("grids", {})
        x_grids = grids_data.get("X", [])
        y_grids = grids_data.get("Y", [])
        
        sorted_x = sorted(x_grids, key=lambda g: g["center"][0])
        sorted_y = sorted(y_grids, key=lambda g: g["center"][1])
        
        origin_x = sorted_x[0]["center"][0] if sorted_x else 0
        origin_y = sorted_y[0]["center"][1] if sorted_y else 0

        def to_world(px, py):
            wx = (px - origin_x) * meter_per_pixel
            wy = -(py - origin_y) * meter_per_pixel 
            return wx, wy
            
        elevation = 0.0
        cleaned_name = floor_name.upper()
        if "2F" in cleaned_name: elevation = 3.5
        elif "3F" in cleaned_name: elevation = 7.0
        elif "4F" in cleaned_name: elevation = 10.5
        elif "R" in cleaned_name or "RF" in cleaned_name: elevation = 14.0
        
        floor_id = str(uuid.uuid4())
        
        sql_lines.append(f"""
        INSERT INTO floors (id, project_id, name, elevation)
        VALUES ('{floor_id}', '{project_id}', '{floor_name}', {elevation});
        """)
        
        # Grids
        # Store for linking
        # list of (obj, uuid)
        created_x_grids = []
        created_y_grids = []
        
        for g in sorted_x:
            cx, cy = g["center"]
            wx, wy = to_world(cx, cy)
            gid = str(uuid.uuid4())
            lbl = escape_sql(g.get("label", "?"))
            sql_lines.append(f"""
            INSERT INTO grids (id, floor_id, axis_type, label, coordinate)
            VALUES ('{gid}', '{floor_id}', 'X', {lbl}, {wx});
            """)
            created_x_grids.append({'obj': g, 'uuid': gid, 'coord': wx})
            
        for g in sorted_y:
            cx, cy = g["center"]
            wx, wy = to_world(cx, cy)
            gid = str(uuid.uuid4())
            lbl = escape_sql(g.get("label", "?"))
            sql_lines.append(f"""
            INSERT INTO grids (id, floor_id, axis_type, label, coordinate)
            VALUES ('{gid}', '{floor_id}', 'Y', {lbl}, {wy});
            """)
            created_y_grids.append({'obj': g, 'uuid': gid, 'coord': wy})

        # Members
        AI_TYPE_MAP = {
            "COLUMN": ("COL", 3.0, 0.0), "GIRDER": ("GIR", 0.6, 2.4), "BEAM": ("BEM", 0.5, 2.4),
            "WALL": ("WAL", 3.0, 0.0), "SLAB": ("SLB", 0.2, 0.0), "FOUNDATION": ("FND", 0.5, -0.5),
            "FOUNDATION_BEAM": ("FGB", 0.6, -0.5), "STAIR": ("STR", 3.0, 0.0), "PIT": ("PIT", 0.5, -0.5),
            "DOMA": ("DOM", 0.15, 0.0), "PARAPET": ("PAR", 1.0, 3.0), "HANDRAIL_WALL": ("HRW", 1.1, 0.0),
            "EAVE": ("EVE", 0.2, 3.0), "WALL_OPENING": ("OPN", 0.0, 0.0), "SLAB_OPENING": ("OPN", 0.0, 0.0),
            "OTHER_LABELED": ("OTH", 1.0, 0.0), "UNKNOWN": ("OTH", 1.0, 0.0),
        }
        
        SECTION_DEFAULTS = {
            "columns": ("COL", 3.0, 0.0), "girders": ("GIR", 0.6, 2.4), "beams": ("BEM", 0.5, 2.4),
            "walls": ("WAL", 3.0, 0.0), "slabs": ("SLB", 0.2, 0.0), "foundations": ("FND", 0.5, -0.5),
            "foundation_beams": ("FGB", 0.6, -0.5), "stairs": ("STR", 3.0, 0.0), "pits": ("PIT", 0.5, -0.5),
            "domas": ("DOM", 0.15, 0.0), "parapets": ("PAR", 1.0, 3.0), "handrail_walls": ("HRW", 1.1, 0.0),
            "eaves": ("EVE", 0.2, 3.0), "wall_openings": ("OPN", 0.0, 0.0), "slab_openings": ("OPN", 0.0, 0.0),
            "others": ("OTH", 1.0, 0.0),
        }

        for section_name, (fallback_type, fallback_h, fallback_z) in SECTION_DEFAULTS.items():
            for item in floor_data.get(section_name, []):
                if "center" not in item: continue
                ai_type = item.get("type", "UNKNOWN").upper()
                db_type, default_height, default_z = AI_TYPE_MAP.get(ai_type, (fallback_type, fallback_h, fallback_z))
                
                cx, cy = item["center"]
                wx, wy = to_world(cx, cy)
                
                if "geometry" in item and item["geometry"]:
                    coords = item["geometry"]
                    xs = [p[0] for p in coords]
                    ys = [p[1] for p in coords]
                    width = (max(xs) - min(xs)) * meter_per_pixel
                    depth = (max(ys) - min(ys)) * meter_per_pixel
                else:
                    width, depth = 0.6, 0.6

                if width < 0.1 or depth < 0.1: continue

                # Grid linking
                closest_grid_x_uuid = "NULL"
                closest_grid_y_uuid = "NULL"
                min_dist_x, min_dist_y = 1.0, 1.0
                
                for g in created_x_grids:
                    dist = abs(g['coord'] - wx)
                    if dist < min_dist_x:
                        min_dist_x = dist
                        closest_grid_x_uuid = f"'{g['uuid']}'"
                
                for g in created_y_grids:
                    dist = abs(g['coord'] - wy)
                    if dist < min_dist_y:
                        min_dist_y = dist
                        closest_grid_y_uuid = f"'{g['uuid']}'"

                mid = str(uuid.uuid4())
                name_val = escape_sql(item.get("label", "?"))
                sql_lines.append(f"""
                INSERT INTO members (
                    id, floor_id, type, name,
                    pos_x, pos_y, pos_z, width, depth, height,
                    is_confirmed, grid_id_x, grid_id_y, is_snapped
                ) VALUES (
                    '{mid}', '{floor_id}', '{db_type}', {name_val},
                    {round(wx, 3)}, {round(wy, 3)}, {round(default_z, 3)},
                    {round(width, 3)}, {round(depth, 3)}, {round(default_height, 3)},
                    true, {closest_grid_x_uuid}, {closest_grid_y_uuid}, true
                );
                """)

    print("\n".join(sql_lines))

if __name__ == "__main__":
    generate_sql()
