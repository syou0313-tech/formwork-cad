
import asyncio
from datetime import datetime
from sqlalchemy import text
from app.db.database import async_session_maker

async def repair_project():
    project_id = "00000000-0000-0000-0000-000000000000"
    project_name = "Shinei Verified Project (Active)"
    
    async with async_session_maker() as db:
        print(f"Creating project record for {project_id}...")
        try:
            # Try full insert first
            await db.execute(text("""
                INSERT INTO projects (id, name, created_at, updated_at, status)
                VALUES (:pid, :name, :now, :now, 'active')
            """), {
                "pid": project_id,
                "name": project_name,
                "now": datetime.utcnow()
            })
            await db.commit()
            print("Project created successfully.")
        except Exception as e:
            print(f"Full insert failed: {e}")
            await db.rollback()
            try:
                # Fallback to minimal insert
                await db.execute(text("INSERT INTO projects (id, name) VALUES (:pid, :name)"), 
                                 {"pid": project_id, "name": project_name})
                await db.commit()
                print("Project created with minimal columns.")
            except Exception as e2:
                print(f"Minimal insert failed: {e2}")

if __name__ == "__main__":
    asyncio.run(repair_project())
