
import asyncio
import os
import sys
import json
import uuid
from sqlalchemy import text

sys.path.append(os.path.join(os.getcwd(), 'backend'))

from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab

TARGET_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000000")

async def seed_reconstruction():
    print(f"Reconstructing data for Project: {TARGET_PROJECT_ID}")
    
    try:
        cols = json.load(open('temp_cols.json', encoding='utf-8'))
    except: cols = []
    
    try:
        walls = json.load(open('walls.json', encoding='utf-8'))
    except: walls = []
    
    try:
        slabs = json.load(open('slabs.json', encoding='utf-8'))
    except: slabs = []
    
    print(f"Loaded: Cols({len(cols)}), Walls({len(walls)}), Slabs({len(slabs)})")

    async with async_session_maker() as session:
        # 1. Wipe
        print("Wiping existing data...")
        await session.execute(text(f"DELETE FROM spatial_columns WHERE project_id = '{TARGET_PROJECT_ID}'"))
        await session.execute(text(f"DELETE FROM spatial_beams WHERE project_id = '{TARGET_PROJECT_ID}'"))
        await session.execute(text(f"DELETE FROM spatial_walls WHERE project_id = '{TARGET_PROJECT_ID}'"))
        await session.execute(text(f"DELETE FROM spatial_slabs WHERE project_id = '{TARGET_PROJECT_ID}'"))
        await session.commit()
        
        # 2. Insert Columns
        success_count = 0
        for i, c in enumerate(cols):
            try:
                # Fallback geometry Strategy
                raw_geom = c.get('geometry') or c.get('net_geometry') or c.get('gross_geometry')
                
                if not raw_geom:
                    # try to create dummy geometry if missing? No, skip for now.
                    print(f"Skipping column {i} (No geometry)")
                    continue

                w_mm = c.get('width_mm', 0) or 0
                d_mm = c.get('depth_mm', 0) or 0
                h_mm = c.get('height_mm', 0) or 0
                name = c.get('column_type_name', 'Unknown')
                cid = uuid.UUID(str(c.get('id'))) if c.get('id') else uuid.uuid4()
                
                # Geometry Handling
                # AsyncPG implies strict types. For ST_GeomFromGeoJSON, we usually pass text/json.
                # If we pass a dict to textual SQL :geom, SQLAlchemy/AsyncPG might try to serialize it.
                # Use json.dumps but WITHOUT ::json cast in SQL, let driver handle string binding
                # OR use ST_GeomFromGeoJSON(:geom::json) AND pass json.dumps string.
                # Wait, last fail was likely UUID mismatch (str vs uuid).
                # Let's fix UUID first.
                
                geom_val = raw_geom
                geom_expr = ":geom"
                
                if isinstance(raw_geom, dict):
                    # Pass as JSON string, cast in SQL
                    geom_val = json.dumps(raw_geom)
                    geom_expr = "ST_SetSRID(ST_GeomFromGeoJSON(:geom::json), 4326)" 
                elif isinstance(raw_geom, str):
                    if raw_geom.startswith('01'):
                        geom_expr = "ST_GeomFromEWKB(decode(:geom, 'hex'))"
                    elif raw_geom.strip().startswith('{'):
                        geom_expr = "ST_SetSRID(ST_GeomFromGeoJSON(:geom::json), 4326)"

                sql = text(f"""
                    INSERT INTO spatial_columns (id, project_id, width_mm, depth_mm, height_mm, column_type_name, geometry)
                    VALUES (:id, :pid, :w, :d, :h, :name, {geom_expr})
                """)
                await session.execute(sql, {
                    "id": cid, # UUID object
                    "pid": TARGET_PROJECT_ID, # UUID object
                    "w": w_mm, "d": d_mm, "h": h_mm, "name": name,
                    "geom": geom_val # String
                })
                await session.commit() # Commit immediately
                success_count += 1
            except Exception as e:
                print(f"Failed to insert column {i}: {e}")
                await session.rollback() # Rollback this single failure to reset session

        print(f"   Column Success: {success_count}/{len(cols)}")

        # 3. Insert Walls
        success_count = 0
        for i, w in enumerate(walls):
            try:
                raw_geom = w.get('geometry') or w.get('net_geometry')
                if not raw_geom:
                    print(f"Skipping wall {i} (No geometry)")
                    continue

                t_mm = w.get('thickness_mm', 0) or 0
                h_mm = w.get('height_mm', 0) or 0
                name = w.get('wall_type_name', 'W1')
                wid = uuid.UUID(str(w.get('id'))) if w.get('id') else uuid.uuid4()
                
                geom_val = raw_geom
                geom_expr = ":geom"
                
                if isinstance(raw_geom, dict):
                    geom_val = json.dumps(raw_geom)
                    geom_expr = "ST_SetSRID(ST_GeomFromGeoJSON(:geom::json), 4326)"
                elif isinstance(raw_geom, str):
                     if raw_geom.startswith('01'):
                        geom_expr = "ST_GeomFromEWKB(decode(:geom, 'hex'))"
                     elif raw_geom.strip().startswith('{'):
                        geom_expr = "ST_SetSRID(ST_GeomFromGeoJSON(:geom::json), 4326)"
                
                sql = text(f"""
                    INSERT INTO spatial_walls (id, project_id, thickness_mm, height_mm, wall_type_name, geometry)
                    VALUES (:id, :pid, :t, :h, :name, {geom_expr})
                """)
                await session.execute(sql, {
                    "id": wid,
                    "pid": TARGET_PROJECT_ID,
                    "t": t_mm, "h": h_mm, "name": name,
                    "geom": geom_val
                })
                await session.commit()
                success_count += 1
            except Exception as e:
                print(f"Failed to insert wall {i}: {e}")
                await session.rollback()
        
        print(f"   Wall Success: {success_count}/{len(walls)}")

        # 4. Insert Slabs
        success_count = 0
        for i, s in enumerate(slabs):
            try:
                raw_geom = s.get('geometry') or s.get('net_geometry')
                if not raw_geom:
                    print(f"Skipping slab {i} (No geometry)")
                    continue

                t_mm = s.get('thickness_mm', 0) or 0
                name = s.get('slab_type_name', 'S1')
                sid = uuid.UUID(str(s.get('id'))) if s.get('id') else uuid.uuid4()
                
                geom_val = raw_geom
                geom_expr = ":geom"
                
                if isinstance(raw_geom, dict):
                    geom_val = json.dumps(raw_geom)
                    geom_expr = "ST_SetSRID(ST_GeomFromGeoJSON(:geom::json), 4326)"
                elif isinstance(raw_geom, str):
                     if raw_geom.startswith('01'):
                        geom_expr = "ST_GeomFromEWKB(decode(:geom, 'hex'))"
                     elif raw_geom.strip().startswith('{'):
                        geom_expr = "ST_SetSRID(ST_GeomFromGeoJSON(:geom::json), 4326)"
                
                sql = text(f"""
                    INSERT INTO spatial_slabs (id, project_id, thickness_mm, slab_type_name, geometry)
                    VALUES (:id, :pid, :t, :name, {geom_expr})
                """)
                await session.execute(sql, {
                    "id": sid,
                    "pid": TARGET_PROJECT_ID,
                    "t": t_mm, "name": name,
                    "geom": geom_val
                })
                await session.commit()
                success_count += 1
            except Exception as e:
                print(f"Failed to insert slab {i}: {e}")
                await session.rollback()
                
        print(f"   Slab Success: {success_count}/{len(slabs)}")
            
        print("Reconstruction Complete!")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed_reconstruction())
