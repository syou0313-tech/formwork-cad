import asyncio
import sys
import os
from sqlalchemy import select, func, text
from uuid import UUID

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project, Floor, Member

async def main():
    print(f"=== Antigravity: Checking DB State (File Output) ===")
    
    async with get_db_session() as db:
        with open("debug_db.txt", "w", encoding="utf-8") as f:
            # Count Projects
            res = await db.execute(select(func.count(Project.id)))
            p_count = res.scalar()
            f.write(f"Total Projects: {p_count}\n")
            
            # List Projects
            projects = (await db.execute(select(Project))).scalars().all()
            for p in projects:
                f.write(f"Project '{p.name}' ({p.id}):\n")
                
                # Count Floors
                f_count = await db.execute(select(func.count(Floor.id)).where(Floor.project_id == p.id))
                fc = f_count.scalar()
                f.write(f"  Floors: {fc}\n")
                
                # Floors IDs
                floors = (await db.execute(select(Floor.id).where(Floor.project_id == p.id))).scalars().all()
                if floors:
                    m_count = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(floors)))
                    mc = m_count.scalar()
                    f.write(f"  Members: {mc}\n")

                    # Count Geometries and Validity
                    solid_count = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(floors), Member.solid_geometry.is_not(None)))
                    net_count = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(floors), Member.net_geometry.is_not(None)))
                    sql = text("""
        SELECT members.id, members.floor_id, members.type, members.name, members.width, members.height, members.depth, members.pos_x, members.pos_y, members.pos_z, members.is_confirmed, members.is_locked, members.is_deleted, ST_AsEWKB(members.geometry) AS geometry, ST_AsEWKB(members.solid_geometry) AS solid_geometry, ST_AsEWKB(members.net_geometry) AS net_geometry, 
        members.formwork_area_sfcgal, members.concrete_volume, members.solid_volume
        FROM members 
        WHERE members.floor_id = ANY(:floor_ids) AND members.type = :type
    """)
                    invalid_2d = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(floors), Member.geometry.is_not(None), func.ST_IsValid(Member.geometry) == False))
                    
                    sc = solid_count.scalar()
                    # Execute the SQL query for 'COL' members to get detailed info
                    result = await db.execute(sql, {"floor_ids": tuple(floors), "type": "COL"})
                    for row in result:
                        solid_status = "OK" if row.solid_geometry else "None"
                        net_status = "OK" if row.net_geometry else "None"
                        is_valid = "N/A" # This would require ST_IsValid on the geometry from the query, not just the count
                        
                        f.write(f"  - {row.name} ({row.type}): Solid={solid_status}, Net={net_status}\n")
                        f.write(f"    Solid Vol: {row.solid_volume}, Net Vol: {row.concrete_volume}, Area: {row.formwork_area_sfcgal}\n")
                    
                    nc = net_count.scalar()
                    iv2 = invalid_2d.scalar()
                    
                    f.write(f"  Solid Geometry: {sc} / {mc}\n")
                    f.write(f"  Net Geometry: {nc} / {mc}\n")
                    f.write(f"  Invalid 2D Geometry: {iv2} / {mc}\n")
                    
                    # Columns
                    m_cols = (await db.execute(select(Member).where(Member.floor_id.in_(floors), Member.type == 'COL'))).scalars().all()
                    f.write(f"  Column Count: {len(m_cols)}\n")
                    
                    for c in m_cols: # List ALL columns to see duplicates
                         f.write(f"    {c.name} Z={c.pos_z} FloorID={c.floor_id}\n")
                else:
                    f.write(f"  Members: 0 (No Floors)\n")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
