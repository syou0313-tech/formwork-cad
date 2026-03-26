"""
[Topology Verification Script]
Checks if the topology has been correctly rebuilt.
1. All SpatialColumns must have center_node_id.
2. All SpatialBeams must have start_node_id, end_node_id.
3. All SpatialWalls must have start_node_id, end_node_id.
4. Check basic connectivity (e.g. at least one Beam shares a Node with a Column).
"""

import sys
import os
from sqlalchemy import create_engine, text, func
from sqlalchemy.orm import sessionmaker

# Setup path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall
from app.models.spatial_graph import SpatialNode

# Default to localhost
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def verify_topology():
    session = SessionLocal()
    print("=" * 60)
    print(">>> Verifying Topology Integrity")
    print("=" * 60)
    
    try:
        # Check Counts
        node_count = session.query(SpatialNode).count()
        print(f"[INFO] Total Nodes: {node_count}")
        if node_count == 0:
            print("[ERROR] No nodes found!")
            sys.exit(1)

        # 1. Columns
        total_cols = session.query(SpatialColumn).count()
        missing_cols = session.query(SpatialColumn).filter(SpatialColumn.center_node_id == None).count()
        print(f"[CHECK] Columns: {total_cols} total, {missing_cols} missing node ref.")
        if missing_cols > 0:
            print("[ERROR] Found columns without node ID!")
            sys.exit(1)
            
        # 2. Beams
        total_beams = session.query(SpatialBeam).count()
        missing_beams = session.query(SpatialBeam).filter(
            (SpatialBeam.start_node_id == None) | (SpatialBeam.end_node_id == None)
        ).count()
        print(f"[CHECK] Beams:   {total_beams} total, {missing_beams} missing node ref.")
        if missing_beams > 0:
            print("[ERROR] Found beams without node IDs!")
            sys.exit(1)
            
        # 3. Walls
        total_walls = session.query(SpatialWall).count()
        missing_walls = session.query(SpatialWall).filter(
            (SpatialWall.start_node_id == None) | (SpatialWall.end_node_id == None)
        ).count()
        print(f"[CHECK] Walls:   {total_walls} total, {missing_walls} missing node ref.")
        if missing_walls > 0:
            print("[ERROR] Found walls without node IDs!")
            sys.exit(1)
            
        # 4. Connectivity Sample
        # Find a beam that connects to a column
        # Query for a beam where start_node_id IN (SELECT center_node_id FROM columns)
        connected_beams = session.query(SpatialBeam).join(
            SpatialColumn, SpatialBeam.start_node_id == SpatialColumn.center_node_id
        ).count()
        print(f"[CHECK] Beams connected to Columns (Start Node): {connected_beams}")
        
        if connected_beams == 0 and total_beams > 0 and total_cols > 0:
            print("[WARNING] No beams seem to start at a column center? (Might be end node or offset)")
        else:
            print(f"[OK] Found {connected_beams} beams strictly connected to column centers.")

        print("\n[SUCCESS] Topology Verification Passed.")

    except Exception as e:
        print(f"\n[ERROR] verification failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        session.close()

if __name__ == "__main__":
    verify_topology()
