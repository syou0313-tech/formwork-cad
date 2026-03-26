import asyncio
import uuid
import sys
import os
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))

from db.session import get_db_session
from db.models import Base, Project, Floor, Member, User, Organization
from core.security import get_password_hash
from geoalchemy2 import WKTElement
from shapely.geometry import box, Polygon, MultiPolygon

# --- Constants & Specs from "積算の鬼" ---

PROJECT_NAME = "Antigravity Mansion Demo"
ORG_NAME = "Shin-Ei Construction"
USER_EMAIL = "admin@example.com"

# Grid Lines (mm -> m for internal storage)
# Y Axis (Maguchi)
Y1 = 0.000
Y2 = 3.500
Y3 = 7.000  # End of Room 2
Y4 = 10.000 # End of Stair/EV

# X Axis (Depth)
X1 = 0.000 # Corridor Edge
X2 = 2.000 # Entrance Line
X3 = 8.000 # Balcony Sash
X4 = 9.500 # Balcony Edge

# Heights (m)
H_1F = 3.500
H_2F = 3.000

# Member Specs (w, d in meters)
COL_C1 = {"w": 0.6, "d": 0.6, "name": "C1"}
COL_C2 = {"w": 0.5, "d": 0.5, "name": "C2"} # Stairs

GIR_G1 = {"w": 0.4, "h": 0.7, "name": "G1"} # X-dir
GIR_G2 = {"w": 0.35, "h": 0.65, "name": "G2"} # Y-dir

BEM_B1 = {"w": 0.3, "h": 0.5, "name": "B1"}

WALL_W1 = {"t": 0.18, "name": "W1"} # Exterior
WALL_W2 = {"t": 0.18, "name": "W2"} # Party wall
WALL_W3 = {"t": 0.20, "name": "W3"} # EV Shaft
WALL_W4 = {"t": 0.12, "name": "W4"} # Misc

SLAB_S1 = {"t": 0.15, "name": "S1"} # Room
SLAB_S2 = {"t": 0.15, "name": "S2"} # Corridor
SLAB_S3 = {"t": 0.15, "name": "S3", "level_offset": -0.1} # Wet area

members_to_add = []

def create_geometry(x, y, w, d):
    # Centered at x, y
    minx = x - w / 2
    miny = y - d / 2
    maxx = x + w / 2
    maxy = y + d / 2
    p = box(minx, miny, maxx, maxy)
    return WKTElement(p.wkt, srid=0)

def add_col(floor_id: uuid.UUID, spec, x, y, h):
    members_to_add.append({
        "floor_id": floor_id,
        "type": "COL",
        "name": spec["name"],
        "width": spec["w"],
        "depth": spec["d"],
        "height": h,
        "pos_x": x,
        "pos_y": y,
        "pos_z": 0, # Relative to floor
        "geometry": create_geometry(x, y, spec["w"], spec["d"])
    })

def add_beam(floor_id: uuid.UUID, spec, x_start, y_start, x_end, y_end, floor_height):
    # Calculate center, length, rotation
    import math
    dx = x_end - x_start
    dy = y_end - y_start
    length = math.sqrt(dx*dx + dy*dy)
    mid_x = (x_start + x_end) / 2
    mid_y = (y_start + y_end) / 2
    
    # Beams are aligned with axis for this simplified generation (rotation handling in geometry is complex without specialized rotation logic in create_geometry, 
    # but for orthogonal grids, we can swap w/d)
    
    w = spec["w"]
    h = spec["h"]
    
    # Determine orientation
    if abs(dx) > abs(dy): # Horizontal (X-axis)
        real_w = length
        real_d = w
    else: # Vertical (Y-axis)
        real_w = w
        real_d = length
        
    members_to_add.append({
        "floor_id": floor_id,
        "type": "GIR", # or BEM
        "name": spec["name"],
        "width": real_w,
        "depth": real_d,
        "height": h,
        "pos_x": mid_x,
        "pos_y": mid_y,
        "pos_z": floor_height - h, # Top aligned
        "geometry": create_geometry(mid_x, mid_y, real_w, real_d)
    })

def add_wall(floor_id: uuid.UUID, spec, x_start, y_start, x_end, y_end, height):
    import math
    dx = x_end - x_start
    dy = y_end - y_start
    length = math.sqrt(dx*dx + dy*dy)
    mid_x = (x_start + x_end) / 2
    mid_y = (y_start + y_end) / 2
    
    thickness = spec["t"]
    if abs(dx) > abs(dy): # Horizontal
        real_w = length
        real_d = thickness
    else:
        real_w = thickness
        real_d = length

    members_to_add.append({
        "floor_id": floor_id,
        "type": "WAL",
        "name": spec["name"],
        "width": real_w,
        "depth": real_d,
        "height": height,
        "pos_x": mid_x,
        "pos_y": mid_y,
        "pos_z": 0,
        "geometry": create_geometry(mid_x, mid_y, real_w, real_d)
    })

def add_slab(floor_id: uuid.UUID, spec, min_x, min_y, max_x, max_y, floor_height):
    w = max_x - min_x
    d = max_y - min_y
    cx = (min_x + max_x) / 2
    cy = (min_y + max_y) / 2
    
    level_offset = spec.get("level_offset", 0)
    
    members_to_add.append({
        "floor_id": floor_id,
        "type": "SLAB",
        "name": spec["name"],
        "width": w,
        "depth": d,
        "height": spec["t"],
        "pos_x": cx,
        "pos_y": cy,
        "pos_z": level_offset, # Usually 0 or -0.1
        "geometry": create_geometry(cx, cy, w, d)
    })

async def seed_data():
    async with get_db_session() as db:
        print("Cleaning up old data...")
        # Simple cleanup logic: Delete project by name
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        project = result.scalar_one_or_none()
        if project:
            # Cascade delete (should happen via DB FKs hopefully, or manual)
            # SQLAlchemy doesn't cascade by default without config. 
            # Manually deleting floors/members is safer.
            await db.execute(delete(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == project.id))))
            await db.execute(delete(Floor).where(Floor.project_id == project.id))
            await db.execute(delete(Project).where(Project.id == project.id))
        
        # Ensure Org/User
        # (Simplified: reuse existing or create)
        result = await db.execute(select(Organization).where(Organization.name == ORG_NAME))
        org = result.scalar_one_or_none()
        if not org:
            org = Organization(name=ORG_NAME, slug="shinei")
            db.add(org)
            await db.commit()
            await db.refresh(org)
            
        result = await db.execute(select(User).where(User.email == USER_EMAIL))
        user = result.scalar_one_or_none()
        if not user:
            user = User(
                email=USER_EMAIL,
                hashed_password=get_password_hash("password123"),
                full_name="Admin User",
                role="admin",
                organization_id=org.id
            )
            db.add(user)
            await db.commit()

        print(f"Creating Project: {PROJECT_NAME}")
        project = Project(name=PROJECT_NAME, organization_id=org.id, description="1K 2Units 10F RC Comprehensive Model")
        db.add(project)
        await db.commit()
        await db.refresh(project)

        # --- Generate 1F & 2F ---
        floors_spec = [
            {"name": "1F", "h": H_1F, "el": 0},
            {"name": "2F", "h": H_2F, "el": 3.5}
        ]
        
        for f_spec in floors_spec:
            floor = Floor(project_id=project.id, name=f_spec["name"], elevation=f_spec["el"], height=f_spec["h"])
            db.add(floor)
            await db.commit()
            await db.refresh(floor)
            
            fid = floor.id
            fh = f_spec["h"]

            # --- Columns (Grid Intersections) ---
            # Y1 Line
            add_col(fid, COL_C1, X1, Y1, fh)
            add_col(fid, COL_C1, X2, Y1, fh) # Entrance
            add_col(fid, COL_C1, X3, Y1, fh) # Sash
            add_col(fid, COL_C1, X4, Y1, fh) # Balcony

            # Y2 Line (Party Wall)
            add_col(fid, COL_C1, X1, Y2, fh)
            add_col(fid, COL_C1, X2, Y2, fh)
            add_col(fid, COL_C1, X3, Y2, fh)
            add_col(fid, COL_C1, X4, Y2, fh)

            # Y3 Line (End Unit)
            add_col(fid, COL_C1, X1, Y3, fh)
            add_col(fid, COL_C1, X2, Y3, fh)
            add_col(fid, COL_C1, X3, Y3, fh)
            add_col(fid, COL_C1, X4, Y3, fh)
            
            # Y4 Line (Stairs/EV) - 2F only needs partial, but putting everywhere for demo
            add_col(fid, COL_C2, X1, Y4, fh) # Stair post
            add_col(fid, COL_C2, X2, Y4, fh) 

            # --- Girders (G1: X-dir, G2: Y-dir) ---
            # X-Direction Girders (Main Spans) on Y1, Y2, Y3
            for y_line in [Y1, Y2, Y3]:
                add_beam(fid, GIR_G1, X1, y_line, X2, y_line, fh) # Corridor-Entrance
                add_beam(fid, GIR_G1, X2, y_line, X3, y_line, fh) # Main Room
                add_beam(fid, GIR_G1, X3, y_line, X4, y_line, fh) # Balcony
            
            # Y-Direction Girders
            for x_line in [X1, X2, X3, X4]:
                add_beam(fid, GIR_G2, x_line, Y1, x_line, Y2, fh) # Unit 1
                add_beam(fid, GIR_G2, x_line, Y2, x_line, Y3, fh) # Unit 2

            # --- Walls ---
            # Exterior Walls (X-dir at Y1, Y3)
            # Unit 1 South (Y1)
            add_wall(fid, WALL_W1, X2, Y1, X3, Y1, fh) # Main room wall
            
            # Unit 2 North (Y3)
            add_wall(fid, WALL_W1, X2, Y3, X3, Y3, fh)

            # Party Wall (Y2)
            add_wall(fid, WALL_W2, X1, Y2, X4, Y2, fh) 
            
            # Corridor Wall (X2)
            add_wall(fid, WALL_W1, X2, Y1, X2, Y2, fh) # Unit 1
            add_wall(fid, WALL_W1, X2, Y2, X2, Y3, fh) # Unit 2
            
            # Balcony Sash Wall (X3) (Usually windows, but adding wall for structure)
            # Adding openings later would be cool, but simple wall for now or partial
            
            # EV Shaft (Y3-Y4, X1-X2 area)
            add_wall(fid, WALL_W3, X1, Y3, X1, Y4, fh) # West
            add_wall(fid, WALL_W3, X2, Y3, X2, Y4, fh) # East
            add_wall(fid, WALL_W3, X1, Y4, X2, Y4, fh) # North (Back)

            # --- Slabs ---
            # Unit 1 Room
            add_slab(fid, SLAB_S1, X2, Y1, X3, Y2, fh)
            # Unit 2 Room
            add_slab(fid, SLAB_S1, X2, Y2, X3, Y3, fh)
            
            # Corridor (Shared)
            add_slab(fid, SLAB_S2, X1, Y1, X2, Y4, fh)
            
            # Balcony
            add_slab(fid, SLAB_S2, X3, Y1, X4, Y2, fh)
            add_slab(fid, SLAB_S2, X3, Y2, X4, Y3, fh)
            
            # Wet Area (Bath/Toilet) - Assuming inside X2 area near corridor
            # Let's say X2 (2.0) to X2+1.5 is wet area
            # Overwriting/Adding specific slab piece
            # Actually, main room slab covers it, but let's add a "Slab Down" visual object?
            # Or separate S1 into (Dry) and (Wet S3)
            # Demo: Just add S3 in a corner
            offset = 0.5 # from wall
            add_slab(fid, SLAB_S3, X2+0.1, Y1+0.1, X2+1.5, Y1+1.5, fh) # Unit 1 Bath

            # --- Stairs (Simplified) ---
            # In area X1-X2, Y3-Y4 is EV, so Y4+? No, Y3-Y4 area is shared by EV and Stairs?
            # Let's put Stairs at Y4 side
            # Slope/Steps are hard in simple box, but let's add a "Slope" object if possible?
            # Currently Member only supports box. We will use a tilted beam or just specific blocks.
            # Representing stairs as a block for volume.
            add_slab(fid, {"name": "Stair Landing", "t": 0.2}, X1, Y4, X2, Y4+2.0, fh/2) # Landing


        # Insert all
        print(f"Inserting {len(members_to_add)} members...")
        # Batch insert
        batch_size = 100
        for i in range(0, len(members_to_add), batch_size):
            batch = members_to_add[i:i+batch_size]
            db_members = [Member(**m) for m in batch]
            db.add_all(db_members)
            await db.commit()
        
        print("Done!")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed_data())
