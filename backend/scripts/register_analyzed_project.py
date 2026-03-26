
import asyncio
import sys
import logging
import json
import uuid
import math
from pathlib import Path
from shapely.geometry import box
from geoalchemy2.shape import from_shape
from geoalchemy2.elements import WKTElement
from sqlalchemy import select, text, func

# Set path BEFORE imports
sys.path.append('/app')

from src.db.session import async_session_maker
from src.db.models import User, Project, Floor, Grid, Member, Organization
from src.core.security import get_password_hash

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("RegisterAnalyzedProject")

# Hardcoded for now, can come from Env
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork"
DATA_DIR = Path("/app/data")

async def register():
    logger.info(f"Using Database URL: {DATABASE_URL}")
    
    async with async_session_maker() as db:
        # 1. Ensure Admin User
        stmt = select(User).where(User.email == "admin@example.com")
        res = await db.execute(stmt)
        user = res.scalar_one_or_none()
        
        if not user:
            logger.info("User 'admin@example.com' not found. Creating...")
            # (Simplification: assuming org exists or creating minimal)
            org_stmt = select(Organization).limit(1)
            res = await db.execute(org_stmt)
            org = res.scalars().first()
            if not org:
                oid = uuid.uuid4()
                org = Organization(id=oid, name="Default Org", slug="default")
                db.add(org)
                await db.flush()
                
            user = User(
                id=uuid.uuid4(),
                email="admin@example.com",
                hashed_password=get_password_hash("password"),
                full_name="Admin User",
                organization_id=org.id,
                is_active=True,
                role="admin"
            )
            db.add(user)
            await db.flush()
            logger.info("Created user: admin@example.com / password")
        else:
            # Ensure org exists for existing user
             if not user.organization_id:
                org_stmt = select(Organization).limit(1)
                res = await db.execute(org_stmt)
                org = res.scalars().first()
                if not org:
                     oid = uuid.uuid4()
                     org = Organization(id=oid, name="Default Org", slug="default")
                     db.add(org)
                     await db.flush()
                user.organization_id = org.id
                db.add(user)
                await db.flush()

        # 2. Setup Project (Create New)
        project_name = f"新栄1丁目 (Polygon-Based) {uuid.uuid4()}"
        pid = uuid.uuid4()
        project = Project(
            id=pid, 
            name=project_name, 
            organization_id=user.organization_id, 
            created_by=user.id,
            description="Polygon-Based Registration (Sho Theory Phase 3)"
        )
        db.add(project)
        await db.flush()

        logger.info(f"Created Project: {project_name} ({pid})")

        # 3. Load JSON Data
        json_path = DATA_DIR / "detected_structure.json"
        if not json_path.exists():
            logger.error(f"File not found: {json_path}")
            return

        with open(json_path, "r", encoding="utf-8") as f:
            all_floors_data = json.load(f)

        # 4. Process Each Floor
        
        # Define Floor Elevations (Hardcoded based on typical RC logic for this project)
        FLOOR_ELEVATIONS = {
            "2F": 3.5,
            "3F": 7.0,
            "4F": 10.5,
            "RF": 14.0,
            "R": 14.0
        }

        for floor_name, floor_data in all_floors_data.items():
            logger.info(f"🏗️ Processing Floor: {floor_name}...")
            
            # Basic Setup
            scale_mm = floor_data.get("scale_mm_per_pixel", 35.285)
            # Default scale often needs calibration. If scale is 1.0, it's uncalibrated.
            if scale_mm == 1.0: scale_mm = 35.285 # Fallback
            
            meter_per_pixel = scale_mm / 1000.0
            
            grids_data = floor_data.get("grids", {})
            x_grids_raw = grids_data.get("X", [])
            y_grids_raw = grids_data.get("Y", [])
            
            # Sort Grids
            sorted_x = sorted(x_grids_raw, key=lambda g: g["center"][0])
            sorted_y = sorted(y_grids_raw, key=lambda g: g["center"][1])
            
            # Origin Logic
            origin_x = sorted_x[0]["center"][0] if sorted_x else 0
            origin_y = sorted_y[0]["center"][1] if sorted_y else 0

            def to_world(px, py):
                wx = (px - origin_x) * meter_per_pixel
                wy = -(py - origin_y) * meter_per_pixel 
                return wx, wy

            # Create Floor Record
            elevation = 0.0
            normalized_name = floor_name.upper().replace("階", "F")
            for k, v in FLOOR_ELEVATIONS.items():
                if k in normalized_name: elevation = v
            
            fid = uuid.uuid4()
            floor = Floor(id=fid, project_id=pid, name=floor_name, elevation=elevation)
            db.add(floor)
            await db.flush()

            # --- Register Grids First ---
            # We store the World Coordinate of each grid to use for snapping
            grid_map_x = [] # list of (coordinate, object)
            grid_map_y = [] 

            for g in sorted_x:
                cx, cy = g["center"]
                wx, wy = to_world(cx, cy)
                grid = Grid(id=uuid.uuid4(), floor_id=fid, axis_type="X", label=g.get("label", "?"), coordinate=wx)
                db.add(grid)
                grid_map_x.append((wx, grid))
            
            for g in sorted_y:
                cx, cy = g["center"]
                wx, wy = to_world(cx, cy) # wy is coordinate for horizontal grid (Y-axis grid)
                grid = Grid(id=uuid.uuid4(), floor_id=fid, axis_type="Y", label=g.get("label", "?"), coordinate=wy)
                db.add(grid)
                grid_map_y.append((wy, grid))
            
            await db.flush()
            
            # --- Snap Function ---
            SNAP_TOLERANCE = 0.3 # 300mm tolerance for OCR jitter

            def round_to_10mm(val):
                """Rounds value to nearest 0.01m (10mm)"""
                return round(val * 100) / 100
            
            def snap_point(wx, wy):
                snapped_x, snapped_y = wx, wy
                grid_x_id, grid_y_id = None, None
                
                # Snap X
                best_dx = SNAP_TOLERANCE
                for gx_coord, gx_obj in grid_map_x:
                    delta = abs(wx - gx_coord)
                    if delta < best_dx:
                        best_dx = delta
                        snapped_x = gx_coord
                        grid_x_id = gx_obj.id
                
                # Snap Y
                best_dy = SNAP_TOLERANCE
                for gy_coord, gy_obj in grid_map_y:
                    delta = abs(wy - gy_coord)
                    if delta < best_dy:
                        best_dy = delta
                        snapped_y = gy_coord
                        grid_y_id = gy_obj.id
                        
                return snapped_x, snapped_y, grid_x_id, grid_y_id

            # --- Register Members with Snapping ---
            
            AI_TYPE_MAP = {
                "COLUMN": ("COL", 3.0), "GIRDER": ("GIR", 0.6), "BEAM": ("BEM", 0.5),
                "WALL": ("WAL", 3.0), "SLAB": ("SLB", 0.2), "FOUNDATION": ("FND", 0.5),
                "FOUNDATION_BEAM": ("FGB", 0.6), "STAIR": ("STR", 3.0), "PIT": ("PIT", 0.5),
                "DOMA": ("DOM", 0.15), "PARAPET": ("PAR", 1.0), "HANDRAIL_WALL": ("HRW", 1.1),
                "EAVE": ("EVE", 0.2), "WALL_OPENING": ("OPN", 0.0), "SLAB_OPENING": ("OPN", 0.0),
                "OTHER_LABELED": ("OTH", 1.0), "UNKNOWN": ("OTH", 1.0),
            }
            
            SECTION_KEYS = ["columns", "girders", "beams", "walls", "slabs", "foundations", "foundation_beams", 
                           "stairs", "pits", "domas", "parapets", "handrail_walls", "eaves", "wall_openings", "others"]

            type_counts = {}

            for section in SECTION_KEYS:
                items = floor_data.get(section, [])
                for item in items:
                    if "center" not in item: continue
                    
                    ai_type = item.get("type", "UNKNOWN").upper()
                    db_type, default_height = AI_TYPE_MAP.get(ai_type, ("OTH", 1.0))
                    
                    # 1. Coordinate Logic (Polygon vs Center)
                    px, py = item["center"]
                    raw_wx, raw_wy = to_world(px, py)
                    
                    # Snap Center (Reference)
                    final_x, final_y, gid_x, gid_y = snap_point(raw_wx, raw_wy)
                    
                    # 2. Geometry Creation (Polygon Priority)
                    wkt_element = None
                    width, depth = 0.0, 0.0
                    
                    if "geometry" in item and item["geometry"] and len(item["geometry"]) >= 3:
                        # Use Actual Detected Polygon
                        coords = item["geometry"]
                        world_coords = [to_world(p[0], p[1]) for p in coords]
                        
                        # Close loop
                        if world_coords[0] != world_coords[-1]:
                            world_coords.append(world_coords[0])
                            
                        # Build WKT
                        coord_str = ", ".join([f"{x} {y}" for x, y in world_coords])
                        wkt_str = f"POLYGON(({coord_str}))"
                        wkt_element = WKTElement(wkt_str, srid=0)
                        
                        # Bounds
                        ws = [p[0] for p in world_coords]
                        ds = [p[1] for p in world_coords]
                        width = round_to_10mm(max(ws) - min(ws))
                        depth = round_to_10mm(max(ds) - min(ds)) 
                    else:
                        # Fallback Box
                        width, depth = 0.6, 0.6
                        if db_type == "COL": width, depth = 0.6, 0.6
                        elif db_type == "WAL": width, depth = 0.2, 3.0
                        
                        half_w, half_d = width/2, depth/2
                        min_x, max_x = raw_wx - half_w, raw_wx + half_w
                        min_y, max_y = raw_wy - half_d, raw_wy + half_d
                        wkt_str = f"POLYGON(({min_x} {min_y}, {max_x} {min_y}, {max_x} {max_y}, {min_x} {max_y}, {min_x} {min_y}))"
                        wkt_element = WKTElement(wkt_str, srid=0)

                    final_z = 0.0 # Relative Z (On Floor)

                    # 3. Garbage Management
                    integrity_status = "VALID"
                    integrity_msg = None
                    if db_type == "OTH": 
                        integrity_status = "IGNORED" 
                        integrity_msg = "Classified as Other"

                    member_id = uuid.uuid4()
                    
                    # Create Member
                    member = Member(
                        id=member_id,
                        floor_id=fid,
                        grid_id_x=gid_x,
                        grid_id_y=gid_y,
                        name=item.get("label", "Unknown"),
                        type=db_type,
                        width=width,
                        depth=depth,
                        height=default_height,
                        pos_x=raw_wx, # Use Raw Center to match Polygon
                        pos_y=raw_wy,
                        pos_z=final_z,
                        geometry=wkt_element, # Assign WKTElement
                        confidence_score=item.get("confidence", 0.0),
                        is_snapped=False, 
                        integrity_status=integrity_status,
                        integrity_message=integrity_msg
                    )
                    
                    db.add(member)
                    type_counts[db_type] = type_counts.get(db_type, 0) + 1

            logger.info(f"Registered {floor_name}: {type_counts}")

        await db.commit()
        logger.info("✅ Project Registered with Grid-Centric Logic.")

if __name__ == "__main__":
    asyncio.run(register())
