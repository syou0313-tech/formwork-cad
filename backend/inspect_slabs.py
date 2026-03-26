import asyncio
import os
import sys

# Add backend to sys.path
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from sqlalchemy import select, func
from geoalchemy2.shape import to_shape
from src.db.session import get_db_session
from src.db.models import Member, Project, Floor
from src.config import settings

import logging
logging.basicConfig()
logging.getLogger('sqlalchemy.engine').setLevel(logging.WARNING)

async def main():
    with open('debug_slabs_out.txt', 'w', encoding='utf-8') as f:
        async with get_db_session() as db:
            # Get latest project
            result = await db.execute(select(Project).order_by(Project.created_at.desc()).limit(1))
            project = result.scalar_one_or_none()
            if not project:
                f.write("No project found.\n")
                return

            f.write(f"Project: {project.name} ({project.id})\n")

            # Get floors
            result = await db.execute(select(Floor).where(Floor.project_id == project.id))
            floors = result.scalars().all()

            for floor in floors:
                f.write(f"-- Floor: {floor.name} ({floor.id}) --\n")
                # Get members
                result = await db.execute(select(Member).where(Member.floor_id == floor.id))
                members = result.scalars().all()
                
                slabs = [m for m in members if m.type == 'SLB']
                cols = [m for m in members if m.type == 'COL']
                domas = [m for m in members if m.type == 'DOM']
                
                f.write(f"  Total Members: {len(members)}\n")
                f.write(f"  Columns: {len(cols)}\n")
                f.write(f"  Slabs: {len(slabs)}\n")
                f.write(f"  Doma: {len(domas)}\n")

                for s in slabs:
                    try:
                        geom_str = to_shape(s.geometry).wkt
                    except Exception:
                        geom_str = str(s.geometry)
                    f.write(f"    Slab {s.name}: Pos({s.pos_x}, {s.pos_y}), W={s.width}, D={s.depth}\n")
                    f.write(f"    Geometry: {geom_str}\n")

                for d in domas:
                    try:
                        geom_str = to_shape(d.geometry).wkt
                    except Exception:
                        geom_str = str(d.geometry)
                    f.write(f"    Doma {d.name}: Pos({d.pos_x}, {d.pos_y})\n")
                    f.write(f"    Geometry: {geom_str}\n")
    print("Done writing to debug_slabs_out.txt")

if __name__ == "__main__":
    asyncio.run(main())
