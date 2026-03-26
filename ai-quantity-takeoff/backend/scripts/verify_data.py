
import sys
import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
import uuid

# Setup path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))
from app.models.spatial import SpatialSlab, SpatialBeam, SpatialColumn

# DB Setup
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def verify_data():
    session = SessionLocal()
    print("="*60)
    print(">>> Verifying Spatial Data (Slabs & Beams)")
    print("="*60)

    # 1. Check Slabs
    print("\n--- [SLABS] Checking Z-coordinates (ALL) ---")
    slabs = session.query(SpatialSlab).order_by(SpatialSlab.floor).all()
    for s in slabs:
        print(f"Slab ID: {s.id}")
        print(f"  Floor: {s.floor}")
        print(f"  Elevation (mm): {s.floor_level_mm}")
        # Geometry is long, skip printing it for all
        # print(f"  Geometry: {s.geometry}")
    
    # 2. Check Beams & Columns nearby
    print("\n--- [BEAMS vs COLUMNS] Checking Connectivity ---")
    beams = session.query(SpatialBeam).limit(5).all()
    for b in beams:
        print(f"Beam ID: {b.id}")
        print(f"  Start Node: {b.start_node_id}")
        print(f"  End Node: {b.end_node_id}")
        # Get nodes if possible? We need to query nodes table but models might not be imported.
        # Let's inspect raw SQL for nodes
        if b.start_node_id:
            n_start = session.execute(text(f"SELECT x, y, is_fixed FROM spatial_nodes WHERE id = '{b.start_node_id}'")).fetchone()
            print(f"    Start Node Pos: {n_start}")
        if b.end_node_id:
            n_end = session.execute(text(f"SELECT x, y, is_fixed FROM spatial_nodes WHERE id = '{b.end_node_id}'")).fetchone()
            print(f"    End Node Pos: {n_end}")
            
    print("\n--- [COLUMNS] ---")
    cols = session.query(SpatialColumn).limit(5).all()
    for c in cols:
        print(f"Column ID: {c.id}")
        print(f"  Center Node: {c.center_node_id}")
        if c.center_node_id:
             n = session.execute(text(f"SELECT x, y, is_fixed FROM spatial_nodes WHERE id = '{c.center_node_id}'")).fetchone()
             print(f"    Node Pos: {n}")

if __name__ == "__main__":
    verify_data()
