import asyncio
import sys
import os
import json
from uuid import UUID
from sqlalchemy import text
from app.db.database import async_session_maker

# Project ID: 00000000-0000-0000-0000-000000000000
TARGET_PROJECT_ID = "00000000-0000-0000-0000-000000000000"

async def check_coordinates():
    print(f"Checking coordinates for Project: {TARGET_PROJECT_ID}")
    
    async with async_session_maker() as session:
        # Check Columns
        print("\n--- Columns ---")
        result = await session.execute(text(f"""
            SELECT id, 
                   ST_AsGeoJSON(geometry) as geojson,
                   width_mm, depth_mm
            FROM spatial_columns 
            WHERE project_id = '{TARGET_PROJECT_ID}'
            LIMIT 3
        """))
        
        for row in result:
            print(f"ID: {row.id}")
            print(f"Dims: {row.width_mm}x{row.depth_mm}")
            print(f"GeoJSON: {row.geojson}")
            
        # Check Beams
        print("\n--- Beams ---")
        result = await session.execute(text(f"""
            SELECT id, 
                   ST_AsGeoJSON(geometry) as geojson,
                   width_mm, length_mm
            FROM spatial_beams
            WHERE project_id = '{TARGET_PROJECT_ID}'
            LIMIT 3
        """))
        


        # Aggregated stats
        with open("coord_check_result.txt", "w") as f:
            f.write("\n--- Coordinate Range ---\n")
            sql = text(f"""
                WITH coords AS (
                    SELECT 
                        ST_X(ST_Centroid(geometry)) as x,
                        ST_Y(ST_Centroid(geometry)) as y
                    FROM spatial_columns
                    WHERE project_id = '{TARGET_PROJECT_ID}'
                    UNION ALL
                    SELECT 
                        ST_X(ST_Centroid(geometry)) as x,
                        ST_Y(ST_Centroid(geometry)) as y
                    FROM spatial_walls
                    WHERE project_id = '{TARGET_PROJECT_ID}'
                )
                SELECT MIN(x) as min_x, MAX(x) as max_x, MIN(y) as min_y, MAX(y) as max_y FROM coords
            """)
            result = await session.execute(sql)
            row = result.fetchone()
            f.write(f"X Range: {row.min_x} ~ {row.max_x}\n")
            f.write(f"Y Range: {row.min_y} ~ {row.max_y}\n")



if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_coordinates())
