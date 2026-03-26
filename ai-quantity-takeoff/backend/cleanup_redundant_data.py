
import asyncio
from sqlalchemy import text
from app.db.database import async_session_maker

async def cleanup():
    # Redundant Project ID (Data was migrated to ...00)
    target_id = "00000000-0000-0000-0000-000000000001"
    
    async with async_session_maker() as db:
        print(f"Deleting redundant project {target_id}...")
        
        # Cascading delete usually handles children, but to be safe/explicit if cascade isn't set up:
        # Delete spatial data first
        tables = ['spatial_columns', 'spatial_beams', 'spatial_walls', 'spatial_slabs']
        for t in tables:
            await db.execute(text(f"DELETE FROM {t} WHERE project_id = :pid"), {"pid": target_id})
            
        # Delete project record
        await db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": target_id})
        await db.commit()
        print("Cleanup complete.")

if __name__ == "__main__":
    asyncio.run(cleanup())
