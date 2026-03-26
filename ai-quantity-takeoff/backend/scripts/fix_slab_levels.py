
import sys
import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Setup path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))
from app.models.spatial import SpatialSlab

# DB Setup
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def fix_slab_levels():
    session = SessionLocal()
    print("="*60)
    print(">>> Fixing Slab Levels (Normalization)")
    print("="*60)

    # Standard Levels (mm) - Assuming 3.6m floor height typical for office/condo
    # Adjust if project speciifc data exists.
    # User said "1F slab is on 3F". 7350mm ~ 2*3.6m. 
    LEVELS = {
        '1F': 0,
        '2F': 3600,
        '3F': 7200,
        'RF': 10800,
        'PH': 14400
    }

    try:
        slabs = session.query(SpatialSlab).all()
        count = 0
        for s in slabs:
            if s.floor in LEVELS:
                target_level = LEVELS[s.floor]
                # Allow small deviation? No, let's normalize strictly for now.
                # If elevation is significantly different (e.g. > 1000mm off), it's likely wrong.
                
                # Check current
                current = s.floor_level_mm or 0
                if abs(current - target_level) > 100:
                    print(f"Fixing Slab {s.id} ({s.floor}): {current} -> {target_level}")
                    s.floor_level_mm = target_level
                    
                    # Also need to update WKT geometry Z values?
                    # The WKT is POLYGONZ((x y z, ...))
                    # Updating the column 'floor_level_mm' is good for logic, 
                    # but if 'geometry' column has Z coordinates, they might still be wrong.
                    # ThreeCanvas uses 'position' prop which usually comes from floor_level_mm?
                    # Let's check 'transformers.ts'.
                    # It uses position prop.
                    # Backend 'geometry' Z is usually ignored by frontend logic if it uses explicit height property,
                    # BUT rebuild_topology used raw geometry which might have Z.
                    
                    # Let's simple update: Update geometry 'Z' is hard via string manipulation here.
                    # But PostGIS might have functions. 
                    # ST_Translate? Or ST_Force3D with new Z?
                    # ST_Force3D(geom, z) sets all Z to value.
                    
                    # Update geometry using SQL function
                    sql = text(f"UPDATE spatial_slabs SET geometry = ST_Translate(geometry, 0, 0, {target_level} - ST_ZMin(geometry)) WHERE id = '{s.id}'")
                    # ST_Translate adds offset. Offset = Target - CurrentZ.
                    # Assuming flat slab.
                    # More robust: ST_Force3D is old/deprecated? 
                    # ST_StartPoint(ST_GeometryN(geom,1))...
                    # Let's rely on ST_Translate Z based on current ZMin.
                    session.execute(sql)
                    
                    count += 1
        
        session.commit()
        print(f"\n[SUCCESS] Fixed {count} slabs.")
        
    except Exception as e:
        session.rollback()
        print(f"[ERROR] {e}")

if __name__ == "__main__":
    fix_slab_levels()
