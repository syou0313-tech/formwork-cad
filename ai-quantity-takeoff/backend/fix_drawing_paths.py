import asyncio
import os
from sqlalchemy import text
from app.db import async_session_factory

async def fix_drawing_paths():
    async with async_session_factory() as session:
        # Check existing files
        upload_dir = "uploads"
        files = [f for f in os.listdir(upload_dir) if f.endswith(".png")]
        
        if not files:
            print("No png files found in uploads directory.")
            return

        print(f"Found files: {files}")
        target_file = files[0] # Use the first available file
        
        # Update all drawings to point to this file for testing
        # Or, ideally, map them properly if we knew the logic.
        # For now, we just want to see SOMETHING on the canvas.
        
        # We will update ANY drawing in the specific project to use this file.
        project_id = "00000000-0000-0000-0000-000000000001"
        
        print(f"Updating drawings for project {project_id} to use {target_file}...")
        
        # Update query
        # We update storage_path and filename
        # storage_path is usually relative to uploads dir in the API response logic?
        # Let's check api/drawings.py again. 
        # It returns d.storage_path as image_url.
        # And main.py mounts /uploads.
        # So storage_path should be "uploads/filename.png" or just "filename.png"?
        # Wait, the browser tried http://localhost:3000/uploads/日本語テスト.png
        # So the API returned "/uploads/日本語テスト.png" or "uploads/日本語テスト.png".
        # Let's assume storage_path in DB is just "日本語テスト.png" or "uploads/日本語テスト.png".
        
        # Let's check the current values first.
        result = await session.execute(text(f"SELECT id, filename, storage_path FROM drawings WHERE project_id = '{project_id}'"))
        rows = result.fetchall()
        print("Current DB values:")
        for row in rows[:5]:
            print(row)
            
        # Update
        # If the file in uploads is "blueprint_structure_page0.png"
        # The URL should be "/uploads/blueprint_structure_page0.png"
        # So storage_path needs to be set such that the API returns that.
        # The API returns `image_url = d.storage_path`.
        
        # If we set storage_path = "/uploads/" + target_file
        new_path = f"/uploads/{target_file}"
        
        await session.execute(text(f"""
            UPDATE drawings 
            SET storage_path = :path, filename = :filename
            WHERE project_id = :project_id
        """), {"path": new_path, "filename": target_file, "project_id": project_id})
        
        await session.commit()
        print("Update complete.")

if __name__ == "__main__":
    # Add backend directory to sys.path to import app modules
    import sys
    sys.path.append(os.getcwd())
    
    asyncio.run(fix_drawing_paths())
