
import sys
import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.append(os.path.join(os.path.dirname(__file__), '../'))
from app.models.spatial import SpatialColumn

# DB Setup
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def check_alignment():
    session = SessionLocal()
    print("="*60)
    print(">>> Checking Column Alignment Across Floors")
    print("="*60)

    # Get all columns sorted by floor
    cols = session.query(SpatialColumn).all()
    
    # Group by "Grid Name" or rough position? 
    # The columns don't have grid names in the model shown so far, just geometry.
    # Let's simple check the range of X/Y values per floor.
    
    floors = {} # {floor: [cols]}
    for c in cols:
        if c.floor not in floors: 
            floors[c.floor] = []
        # Get centroid
        # Geometry is WKB element
        # We need to parse it? Or rely on center_node_id if available?
        # Let's inspect center_node_id first as we just rebuilt topology.
        # But wait, User said "No changes", maybe frontend didn't reload or DB update failed? 
        # But previous script said "Success".
        
        # Let's use the DB query output for raw values.
        # ST_X(ST_Centroid(geometry))
        
        floors[c.floor].append(c)

    # Query centroids using SQL for standard scalar types
    stats = {}
    for floor in floors.keys():
        sql = text(f"""
            SELECT MIN(ST_X(ST_Centroid(geometry))) as min_x, 
                   MAX(ST_X(ST_Centroid(geometry))) as max_x,
                   AVG(ST_X(ST_Centroid(geometry))) as avg_x,
                   COUNT(*) as count
            FROM spatial_columns 
            WHERE floor = '{floor}'
        """)
        res = session.execute(sql).fetchone()
        stats[floor] = res

    print("\n--- Coordinate Stats (X-Axis) ---")
    for fl, stat in stats.items():
        print(f"Floor {fl}: Count={stat.count}, Min X={stat.min_x:.2f}, Max X={stat.max_x:.2f}, Avg X={stat.avg_x:.2f}")

    print("\n--- Hypothesis Check ---")
    # If 1F has X range 0-1000 and 2F has 0-2000 for same building, scale is wrong.
    # Or if avg is vastly different, alignment is wrong.
    
if __name__ == "__main__":
    check_alignment()
