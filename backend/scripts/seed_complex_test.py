
import asyncio
import uuid
import sys
import os
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Base, Project, Floor, Member, User, Organization
from src.core.security import get_password_hash
from geoalchemy2 import WKTElement
from shapely.geometry import box

# --- Constants & Specs ---

PROJECT_NAME = "Antigravity Complex Test"
ORG_NAME = "Shin-Ei Construction"
USER_EMAIL = "admin@example.com"

# Grid Lines (mm -> m)
# Y Axis
Y1 = 0.000
Y2_5 = 3.500
Y5 = 7.000
Y7 = 10.000 # EV Shaft End

# X Axis
X1 = 0.000
X3 = 3.000
X6 = 6.000
X8 = 8.000 # Balcony

# Heights (m)
H_1F = 3.500
H_2F = 3.200
H_3F = 3.000 # PH

# Member Specs
COL_C1 = {"w": 0.6, "d": 0.6, "name": "C1"}
COL_C2 = {"w": 0.5, "d": 0.5, "name": "C2"}

GIR_G1 = {"w": 0.4, "h": 0.7, "name": "G1"} 
GIR_G2 = {"w": 0.35, "h": 0.65, "name": "G2"}
BEM_B1 = {"w": 0.3, "h": 0.5, "name": "B1"}

WALL_W1 = {"t": 0.20, "name": "W1"} # Ext
WALL_W2 = {"t": 0.18, "name": "W2"} # Int
WALL_W3 = {"t": 0.12, "name": "W3"} # Partition
WALL_W4 = {"t": 0.15, "name": "W4"} # Bath

SLAB_S1 = {"t": 0.15, "name": "S1"} 
SLAB_S2 = {"t": 0.18, "name": "S2"} # Corridor
SLAB_S3 = {"t": 0.15, "name": "S3", "level_offset": -0.15} # Bath Sunken

# Openings
OPN_WIN_S = {"w": 0.6, "h": 0.6, "name": "AW1 (Small)"} # 0.36m2 -> Ignore
OPN_WIN_L = {"w": 1.8, "h": 2.0, "name": "AW2 (Large)"} # 3.6m2 -> Deduct
OPN_DOOR  = {"w": 0.9, "h": 2.1, "name": "AD1 (Door)"}  # 1.89m2 -> Deduct

members_to_add = []

def create_geometry(x, y, w, d):
    minx = x - w / 2
    miny = y - d / 2
    maxx = x + w / 2
    maxy = y + d / 2
    p = box(minx, miny, maxx, maxy)
    return WKTElement(p.wkt, srid=0)

def add_member(floor_id, m_type, spec, x, y, z_base, f_height, w_override=None, d_override=None, h_override=None):
    w = w_override if w_override is not None else spec.get("w", spec.get("t", 0.1))
    d = d_override if d_override is not None else spec.get("d", spec.get("t", 0.1))
    h = h_override if h_override is not None else spec.get("h", f_height) # Default to full height
    
    # Correction for Walls/Beams length logic
    # callers should calculate center (x,y) and real w/d
    
    members_to_add.append({
        "floor_id": floor_id,
        "type": m_type,
        "name": spec["name"],
        "width": w,
        "depth": d,
        "height": h,
        "pos_x": x,
        "pos_y": y,
        "pos_z": z_base,
        "geometry": create_geometry(x, y, w, d)
    })

def add_straight_wall(fid, spec, x1, y1, x2, y2, height, z=0):
    import math
    dx = x2 - x1
    dy = y2 - y1
    length = math.sqrt(dx*dx + dy*dy)
    mid_x = (x1 + x2) / 2
    mid_y = (y1 + y2) / 2
    
    t = spec["t"]
    if abs(dx) > abs(dy):
        w, d = length, t
    else:
        w, d = t, length
        
    add_member(fid, "WAL", spec, mid_x, mid_y, z, height, w_override=w, d_override=d, h_override=height)
    return mid_x, mid_y, w, d # Return geometry for opening placement

def add_beam_between(fid, spec, x1, y1, x2, y2, floor_h):
    import math
    dx = x2 - x1
    dy = y2 - y1
    length = math.sqrt(dx*dx + dy*dy)
    mid_x = (x1 + x2) / 2
    mid_y = (y1 + y2) / 2
    
    w_spec = spec["w"]
    if abs(dx) > abs(dy):
        w, d = length, w_spec
    else:
        w, d = w_spec, length
        
    h = spec["h"]
    z = floor_h - h
    add_member(fid, "GIR", spec, mid_x, mid_y, z, h, w_override=w, d_override=d, h_override=h)

def add_slab_rect(fid, spec, x_min, y_min, x_max, y_max):
    w = x_max - x_min
    d = y_max - y_min
    cx = (x_min + x_max) / 2
    cy = (y_min + y_max) / 2
    t = spec["t"]
    z = spec.get("level_offset", 0)
    add_member(fid, "SLB", spec, cx, cy, z, t, w_override=w, d_override=d, h_override=t)

def add_opening(fid, spec, wall_x, wall_y, wall_w, wall_d, offset_from_center=0.0):
    # Place opening in the wall
    # Determine orientation
    if wall_w > wall_d: # Wall is Horizontal
        ox = wall_x + offset_from_center
        oy = wall_y
        ow = spec["w"]
        od = wall_d + 0.1 # Thicker than wall to ensure cut
    else: # Wall is Vertical
        ox = wall_x
        oy = wall_y + offset_from_center
        ow = wall_w + 0.1
        od = spec["w"] # Width of opening is along the wall length
        
    oh = spec["h"]
    oz = 0.8 # Sill height
    
    add_member(fid, "OPN", spec, ox, oy, oz, oh, w_override=ow, d_override=od, h_override=oh)


async def seed_data():
    async with get_db_session() as db:
        print("Cleaning up match Project...")
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        project = result.scalar_one_or_none()
        if project:
             # Cascade delete via floors
             floors = await db.execute(select(Floor).where(Floor.project_id == project.id))
             for floor in floors.scalars():
                 await db.execute(delete(Member).where(Member.floor_id == floor.id))
             await db.execute(delete(Floor).where(Floor.project_id == project.id))
             await db.execute(delete(Project).where(Project.id == project.id))
        
        # Org/User (Reuse)
        result = await db.execute(select(Organization).where(Organization.name == ORG_NAME))
        org = result.scalar_one_or_none()
        if not org:
             print("Please run basic seed first to create Org")
             return
             
        # Create Project
        print(f"Creating Project: {PROJECT_NAME}")
        project = Project(name=PROJECT_NAME, organization_id=org.id, description="Complex Test: Setbacks, Bathrooms, Openings")
        db.add(project)
        await db.commit()
        await db.refresh(project)

        # ==========================================
        # 1F: Full Footprint, Bathroom, Openings
        # ==========================================
        f1 = Floor(project_id=project.id, name="1F", elevation=0)
        db.add(f1)
        await db.commit(); await db.refresh(f1)
        
        # Grid: X1..X6, Y1..Y5
        # Columns
        for x in [X1, X3, X6]:
            for y in [Y1, Y2_5, Y5]:
                add_member(f1.id, "COL", COL_C1, x, y, 0, H_1F)
        
        # Girders (Perimeter)
        add_beam_between(f1.id, GIR_G1, X1, Y1, X6, Y1, H_1F)
        add_beam_between(f1.id, GIR_G1, X1, Y5, X6, Y5, H_1F)
        add_beam_between(f1.id, GIR_G1, X1, Y1, X1, Y5, H_1F)
        add_beam_between(f1.id, GIR_G1, X6, Y1, X6, Y5, H_1F)
        
        # Walls with Openings
        # South Wall (X1-X6 @ Y1)
        # Unit 1 side
        wx, wy, ww, wd = add_straight_wall(f1.id, WALL_W1, X1, Y1, X3, Y1, H_1F)
        add_opening(f1.id, OPN_WIN_L, wx, wy, ww, wd) # Large Window
        
        # Unit 2 side
        wx, wy, ww, wd = add_straight_wall(f1.id, WALL_W1, X3, Y1, X6, Y1, H_1F)
        add_opening(f1.id, OPN_WIN_S, wx, wy, ww, wd) # Small Window (Ignore)
        
        # East Wall (X6)
        wx, wy, ww, wd = add_straight_wall(f1.id, WALL_W1, X6, Y1, X6, Y5, H_1F)
        
        # North Wall (X1-X6 @ Y5)
        wx, wy, ww, wd = add_straight_wall(f1.id, WALL_W1, X1, Y5, X6, Y5, H_1F)
        add_opening(f1.id, OPN_DOOR, wx, wy, ww, wd) # Entrance Door
        
        # West Wall (X1)
        add_straight_wall(f1.id, WALL_W1, X1, Y1, X1, Y5, H_1F)
        
        # Slabs
        # Main Slab
        add_slab_rect(f1.id, SLAB_S1, X1, Y1, X6, Y5)
        
        # Bathroom (Unit 1 corner)
        # X1-X3, Y1-Y2.5 area is Unit 1 Living
        # Let's put Bath at X1..X1+1.5, Y4..Y5 (North West corner)
        # Actually North is Y5.
        # Define Bath Walls: (X1, Y4) to (X1+1.5, Y5)
        bath_x_end = X1 + 1.5
        bath_y_start = Y5 - 1.5
        
        # Partition Walls
        add_straight_wall(f1.id, WALL_W4, X1, bath_y_start, bath_x_end, bath_y_start, H_1F) # South of Bath
        add_straight_wall(f1.id, WALL_W4, bath_x_end, bath_y_start, bath_x_end, Y5, H_1F) # East of Bath
        
        # Sunken Slab
        add_slab_rect(f1.id, SLAB_S3, X1+0.1, bath_y_start+0.1, bath_x_end-0.1, Y5-0.1)
        
        
        # ==========================================
        # 2F: Setback (North side is smaller)
        # ==========================================
        f2 = Floor(project_id=project.id, name="2F", elevation=H_1F)
        db.add(f2)
        await db.commit(); await db.refresh(f2)
        
        # 2F only covers Y1..Y2_5 (Half depth) - huge setback
        
        # Columns
        for x in [X1, X3, X6]:
            for y in [Y1, Y2_5]:
                add_member(f2.id, "COL", COL_C1, x, y, 0, H_2F)
        
        # Girders
        add_beam_between(f2.id, GIR_G1, X1, Y1, X6, Y1, H_2F)
        add_beam_between(f2.id, GIR_G1, X1, Y2_5, X6, Y2_5, H_2F)
        add_beam_between(f2.id, GIR_G1, X1, Y1, X1, Y2_5, H_2F)
        add_beam_between(f2.id, GIR_G1, X6, Y1, X6, Y2_5, H_2F)
        
        # Walls
        add_straight_wall(f2.id, WALL_W1, X1, Y1, X6, Y1, H_2F)
        add_straight_wall(f2.id, WALL_W1, X6, Y1, X6, Y2_5, H_2F)
        add_straight_wall(f2.id, WALL_W1, X6, Y2_5, X1, Y2_5, H_2F) # Setback line
        add_straight_wall(f2.id, WALL_W1, X1, Y2_5, X1, Y1, H_2F)
        
        # Slab
        add_slab_rect(f2.id, SLAB_S1, X1, Y1, X6, Y2_5)
        
        # Roof Balcony Slab (on 1F Roof, but technically 2F floor level outside)
        # Using S2 for Balcony
        add_slab_rect(f2.id, SLAB_S2, X1, Y2_5, X6, Y5)
        
        
        # ==========================================
        # 3F: Penthouse (Small Room)
        # ==========================================
        f3 = Floor(project_id=project.id, name="3F/PH", elevation=H_1F + H_2F)
        db.add(f3)
        await db.commit(); await db.refresh(f3)
        
        # Just a small EV room at X1..X3, Y1..Y1.5
        add_member(f3.id, "COL", COL_C2, X1, Y1, 0, H_3F)
        add_member(f3.id, "COL", COL_C2, X3, Y1, 0, H_3F)
        add_member(f3.id, "COL", COL_C2, X1, Y1+1.5, 0, H_3F)
        add_member(f3.id, "COL", COL_C2, X3, Y1+1.5, 0, H_3F)
        
        add_straight_wall(f3.id, WALL_W1, X1, Y1, X3, Y1, H_3F)
        add_straight_wall(f3.id, WALL_W1, X3, Y1, X3, Y1+1.5, H_3F)
        add_straight_wall(f3.id, WALL_W1, X3, Y1+1.5, X1, Y1+1.5, H_3F)
        add_straight_wall(f3.id, WALL_W1, X1, Y1+1.5, X1, Y1, H_3F)
        
        add_slab_rect(f3.id, SLAB_S1, X1, Y1, X3, Y1+1.5)

        # Batch insert
        print(f"Inserting {len(members_to_add)} members...")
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
