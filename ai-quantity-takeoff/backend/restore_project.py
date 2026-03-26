
import asyncio
from uuid import UUID
from datetime import datetime
from sqlalchemy import text
from app.db.database import async_session_maker

async def restore_project():
    project_id = "00000000-0000-0000-0000-000000000001"
    project_name = "Shinei Verified Data (Restored)"
    
    async with async_session_maker() as db:
        print(f"Checking if project {project_id} exists...")
        result = await db.execute(text("SELECT id FROM projects WHERE id = :pid"), {"pid": project_id})
        exists = result.scalar()
        
        if exists:
            print(f"Project {project_id} ('{project_name}') already exists.")
        else:
            print(f"Restoring project record for {project_id}...")
            # Assuming minimal columns: id, name, created_at, updated_at
            # Adjust columns if error occurs
            try:
                await db.execute(text("""
                    INSERT INTO projects (id, name, created_at, updated_at, status)
                    VALUES (:pid, :name, :now, :now, 'active')
                """), {
                    "pid": project_id,
                    "name": project_name,
                    "now": datetime.utcnow(),
                })
                await db.commit()
                print("Project restored successfully.")
            except Exception as e:
                print(f"Error inserting using common columns: {e}")
                # Fallback to minimal
                try:
                    await db.execute(text("INSERT INTO projects (id, name) VALUES (:pid, :name)"), 
                                     {"pid": project_id, "name": project_name})
                    await db.commit()
                    print("Project restored with minimal columns.")
                except Exception as e2:
                     print(f"Failed minimal insert: {e2}")

if __name__ == "__main__":
    asyncio.run(restore_project())
