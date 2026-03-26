
import asyncio
import os
import sys
import json
import uuid

# Backendパスの追加
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from app.db.database import async_session_maker, engine
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from app.models.application import Project
from sqlalchemy import delete, select
from geoalchemy2.functions import ST_GeomFromText, ST_SnapToGrid, ST_MakeValid

# ターゲットプロジェクト: User View (...00)
TARGET_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000000")

async def seed_from_fragments():
    print(f"🚀 Restoring data for Project ID: {TARGET_PROJECT_ID}")
    
    # Load Fragments
    try:
        walls_data = json.load(open('walls.json', encoding='utf-8'))
        cols_data = json.load(open('temp_cols.json', encoding='utf-8'))
        slabs_data = json.load(open('slabs.json', encoding='utf-8'))
        # Beams might be missing or in another file, checking...
        beams_data = [] 
        if os.path.exists('backend/data/mock_detections/shinei_verified_complete.json'):
             full = json.load(open('backend/data/mock_detections/shinei_verified_complete.json', encoding='utf-8'))
             beams_data = full.get('beams', [])

        print(f"Loaded: Walls({len(walls_data)}), Cols({len(cols_data)}), Slabs({len(slabs_data)}), Beams({len(beams_data)})")
    except Exception as e:
        print(f"❌ Error loading JSONs: {e}")
        return

    async with async_session_maker() as session:
        # 1. Clean Wipe
        print("🧹 Cleaning existing data...")
        await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == TARGET_PROJECT_ID))
        await session.execute(delete(SpatialBeam).where(SpatialBeam.project_id == TARGET_PROJECT_ID))
        await session.execute(delete(SpatialWall).where(SpatialWall.project_id == TARGET_PROJECT_ID))
        await session.execute(delete(SpatialSlab).where(SpatialSlab.project_id == TARGET_PROJECT_ID))
        
        # 2. Insert Columns
        for item in cols_data:
            # WKT construction (simplified)
            # Assuming item has min_x, min_y, etc. or geometry text
            # This part needs to be adapted to the actual JSON schema of temp_cols.json
            # Since I haven't seen the schema of temp_cols.json, I will use a generic approach or try standard schema
            
            # Note: Assuming standard schema for now. Logic needs to be robust.
            # If schema is different, this will fail.
            pass 
            # I need to know the schema of temp_cols.json first!
            
        # ... (Aborting implementation until Schema is verified)

if __name__ == "__main__":
    # Just printing schema for now to be safe
    try:
        cols_data = json.load(open('temp_cols.json', encoding='utf-8'))
        print(f"DEBUG: temp_cols.json first item keys: {cols_data[0].keys() if cols_data else 'Empty'}")
        
        walls_data = json.load(open('walls.json', encoding='utf-8'))
        print(f"DEBUG: walls.json first item keys: {walls_data[0].keys() if walls_data else 'Empty'}")
        
    except Exception as e:
        print(e)
