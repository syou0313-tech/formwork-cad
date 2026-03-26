
import sys
sys.path.append('/app')
import uuid
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from src.config import settings

def update_image():
    db_url = settings.DATABASE_URL
    if "postgresql+asyncpg://" in db_url:
        db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    
    engine = create_engine(db_url)
    SessionLocal = sessionmaker(bind=engine)
    
    project_id = 'f853e5d1-5e93-48c3-ad8b-f01363186f7e'
    floor_id = 'defe0cfe-6e9f-4638-b05c-e124bae3b95b'
    # Use standard slash
    image_path = '/uploads/新栄1丁目_構造図_page_10.png'
    # Note: User file in uploads might be '新栄1丁目　構造図_page_10.png' (full width space).
    # Since I updated main.py, let's verify if the browser can access it.
    # Usually browser encodes it.
    # The file on disk is '新栄1丁目　構造図_page_10.png'
    # I should use the exact filename.
    real_filename = '新栄1丁目　構造図_page_10.png'
    image_path = f'/uploads/{real_filename}'

    sql = text("""
        UPDATE projects 
        SET settings = jsonb_set(
            COALESCE(settings, '{}'), 
            '{floor_images}', 
            jsonb_build_object(:floor_id, :image_path)
        ) 
        WHERE id = :project_id
    """)
    
    with SessionLocal() as db:
        try:
            db.execute(sql, {
                "floor_id": floor_id, 
                "image_path": image_path,
                "project_id": project_id
            })
            db.commit()
            print("Successfully updated project settings with image path.")
        except Exception as e:
            print(f"Error: {e}")
            db.rollback()

if __name__ == "__main__":
    update_image()
