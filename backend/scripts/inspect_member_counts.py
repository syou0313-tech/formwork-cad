import asyncio
import sys
from sqlalchemy import select, func
from src.db.session import get_db_session
from src.db.models import Project, Floor, Member

async def main():
    output_path = "backend/debug_member_counts_out.txt"
    async with get_db_session() as session:
        # Projects
        projects = (await session.execute(select(Project))).scalars().all()
        
        with open(output_path, "w", encoding="utf-8") as f:
            for project in projects:
                f.write(f"=== Project: {project.name} ({project.id}) ===\n")
                
                # Floors
                floors = (await session.execute(
                    select(Floor).where(Floor.project_id == project.id).order_by(Floor.elevation)
                )).scalars().all()
                
                if not floors:
                    f.write("  No floors found.\n")
                    continue

                for floor in floors:
                    f.write(f"  Floor: {floor.name} (ID: {floor.id}, Elevation: {floor.elevation})\n")
                    
                    # Member Counts by Type
                    stmt = (
                        select(Member.type, func.count(Member.id))
                        .where(Member.floor_id == floor.id)
                        .group_by(Member.type)
                    )
                    counts = (await session.execute(stmt)).all()
                    
                    if not counts:
                        f.write("    No members found.\n")
                    else:
                        for type_, count in counts:
                            f.write(f"    - {type_}: {count}\n")
    print(f"Output written to {output_path}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
