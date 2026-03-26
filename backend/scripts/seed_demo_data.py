
import sys
import os
import asyncio
from sqlalchemy import select, delete
from shapely.geometry import box

# Add backend root to path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member
from geoalchemy2 import WKTElement

async def seed():
    print("Connecting to database...")
    async with async_session_maker() as db:
        print("Finding latest project...")
        res = await db.execute(select(Project).order_by(Project.created_at.desc()).limit(1))
        project = res.scalar_one_or_none()
        
        if not project:
            print("No project found! Please create one via UI first.")
            return
            
        print(f"Target Project: {project.name} ({project.id})")

        # Get or Create 1F
        res = await db.execute(select(Floor).where(Floor.project_id == project.id).limit(1))
        floor = res.scalar_one_or_none()
        if not floor:
            print("Creating 1F...")
            floor = Floor(project_id=project.id, name="1F", elevation=0.0)
            db.add(floor)
            await db.commit()
            await db.refresh(floor)
        else:
            print(f"Target Floor: {floor.name} ({floor.id})")
        
        # Cleanup existing members on this floor
        print("Cleaning up existing members...")
        await db.execute(delete(Member).where(Member.floor_id == floor.id))
        
        print("Inserting demo members (Unit: m)...")
        # 10m x 10m area = 10.0m x 10.0m
        # Origin at (0,0) = Center of bottom-left column
        
        members_def = [
            # Columns (0.6x0.6)
            {"name": "C1", "type": "COL", "x": 0.0, "y": 0.0, "w": 0.6, "d": 0.6},
            {"name": "C1", "type": "COL", "x": 10.0, "y": 0.0, "w": 0.6, "d": 0.6},
            {"name": "C1", "type": "COL", "x": 10.0, "y": 10.0, "w": 0.6, "d": 0.6},
            {"name": "C1", "type": "COL", "x": 0.0, "y": 10.0, "w": 0.6, "d": 0.6},
            
            # Walls (Thickness 0.2)
            # W1 connecting columns
            # Top (Y=10.0)
            {"name": "W1", "type": "WAL", "x": 5.0, "y": 10.0, "w": 9.4, "d": 0.2},
            # Bottom (Y=0.0)
            {"name": "W1", "type": "WAL", "x": 5.0, "y": 0.0, "w": 9.4, "d": 0.2},
            # Right (X=10.0) - Vertical: Width=0.2, Depth=9.4
            {"name": "W1", "type": "WAL", "x": 10.0, "y": 5.0, "w": 0.2, "d": 9.4},
            # Left (X=0.0) - Vertical
            {"name": "W1", "type": "WAL", "x": 0.0, "y": 5.0, "w": 0.2, "d": 9.4},
        ]
        
        new_members = []
        for m_data in members_def:
            w = m_data["w"]
            d = m_data["d"]
            x = m_data["x"]
            y = m_data["y"]
            
            # Create Geometry (Polygon for 2D)
            # Box takes (minx, miny, maxx, maxy)
            minx = x - w/2
            maxx = x + w/2
            miny = y - d/2
            maxy = y + d/2
            poly = box(minx, miny, maxx, maxy)
            
            new_m = Member(
                floor_id=floor.id,
                type=m_data["type"],
                name=m_data["name"],
                width=w, depth=d, height=3.0,
                pos_x=float(x), pos_y=float(y), pos_z=0.0,
                geometry=WKTElement(poly.wkt, srid=0)
            )
            new_members.append(new_m)
        
        db.add_all(new_members)
        await db.commit()
        print(f"Seeding complete. Inserted {len(new_members)} members.")

if __name__ == "__main__":
    asyncio.run(seed())
