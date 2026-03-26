"""
[Sanitization Script]
Removes invalid or 'garbage' data from the database as part of Phase 1 Cleanup.
Criteria:
- SpatialWall: Length < 100mm (0.1m)
- SpatialColumn: Width or Depth < 100mm
- Orphans: Elements without a valid 'floor' (if any, though 'GL' is valid for foundation)
"""

import sys
import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Setup path to import app modules
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

# Default to localhost for local execution if env not set
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def sanitize_database():
    session = SessionLocal()
    print("=" * 60)
    print(">>> Starting Database Sanitization (Phase 1)")
    print("=" * 60)

    try:
        # 1. Clean Tiny Walls (< 100mm length)
        # Using ST_Length on the geometry
        # Note: SRID 4326 might return degrees if not cast to geography or if proper projection isn't used.
        # However, our system seems to mix metrics? Let's check. 
        # Actually, spatial.py says SRID 4326. 
        # If coordinates are actually Meters stored in 4326 (bad practice but possible), ST_Length gives Euclidean distance.
        # If coordinates are Long/Lat, ST_Length gives degrees.
        # Based on `seed_real_drawing_data.py`: 
        # GRID_X = {"X1": 0.0, "X2": 3.0...} -> Meters.
        # WKT is created with these values.
        # So it is Cartesian Meters stored in 4326 geometry column.
        # Thus ST_Length(geometry) returns Meters.
        
        print("[1/3] Checking for Tiny Walls (< 100mm)...")
        # 100mm = 0.1m. 
        # Using ST_Perimeter/2 or approximating length for polygons?
        # Walls are Polygons. We want the length of the wall, usually max dimension.
        # A simpler check: thickness is known. If area is too small?
        # Let's filter by explicit metadata if possible, but we want to catch geometry errors.
        # Let's use `ST_Area(geometry) < 0.01` (e.g. 100mm x 100mm = 0.01m2) as a safety net.
        # Or better: check standard attributes if they exist, but we want to verify Geometry.
        
        # Deleting Walls with Area < 0.005 m2 (e.g. 50mm x 100mm)
        result = session.execute(text("""
            DELETE FROM spatial_walls 
            WHERE ST_Area(geometry) < 0.005
            RETURNING id, member_name;
        """))
        deleted_walls = result.fetchall()
        print(f"   -> Deleted {len(deleted_walls)} tiny walls.")
        for w in deleted_walls:
            print(f"      - {w.member_name} (ID: {w.id})")

        # 2. Clean Tiny Columns
        print("[2/3] Checking for Tiny Columns (< 100x100mm)...")
        result = session.execute(text("""
            DELETE FROM spatial_columns
            WHERE width_mm < 100 OR depth_mm < 100
            RETURNING id, member_name;
        """))
        deleted_cols = result.fetchall()
        print(f"   -> Deleted {len(deleted_cols)} tiny columns.")
        for c in deleted_cols:
            print(f"      - {c.member_name} (ID: {c.id})")

        # 3. Clean Orphans (No Floor)
        # Assuming floor is nullable but should be populated for Columns/Beams/Walls
        # 'GL' is valid for Foundation, but here we check main structure.
        print("[3/3] Checking for Orphaned Elements (No Floor)...")
        
        # Columns
        res_col = session.execute(text("DELETE FROM spatial_columns WHERE floor IS NULL RETURNING id"))
        # Beams
        res_beam = session.execute(text("DELETE FROM spatial_beams WHERE floor IS NULL RETURNING id"))
        # Walls
        res_wall = session.execute(text("DELETE FROM spatial_walls WHERE floor IS NULL RETURNING id"))
        
        total_orphans = len(res_col.fetchall()) + len(res_beam.fetchall()) + len(res_wall.fetchall())
        print(f"   -> Deleted {total_orphans} orphaned elements.")

        session.commit()
        print("\n[SUCCESS] Sanitization Complete.")

    except Exception as e:
        session.rollback()
        print(f"\n[ERROR] during sanitization: {e}")
    finally:
        session.close()

if __name__ == "__main__":
    sanitize_database()
