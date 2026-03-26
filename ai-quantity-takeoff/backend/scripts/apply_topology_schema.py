"""
[Schema Migration Custom Script]
Part of Phase 1: Topology Normalization.
1. Creates new tables defined in spatial_graph.py (SpatialNode, SpatialEdge) if they don't exist.
2. Alters existing spatial tables (columns, beams, walls) to add Foreign Keys to SpatialNode.
"""

import sys
import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Setup path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

from app.db.database import Base
# Import models to register them with Base.metadata
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from app.models.spatial_graph import SpatialNode, SpatialEdge

# Default to localhost
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)

def apply_schema_changes():
    print("=" * 60)
    print(">>> Applying Topology Schema Changes")
    print("=" * 60)
    
    # 1. Create new tables (SpatialNode, SpatialEdge)
    print("[1/2] Creating missing tables (if any)...")
    Base.metadata.create_all(bind=engine)
    print("   -> Done. (spatial_nodes, spatial_edges should exist now)")

    # 2. Alter existing tables
    print("[2/2] Adding Foreign Keys to spatial tables...")
    
    with engine.connect() as conn:
        # SpatialColumn
        print("   -> Altering spatial_columns...")
        conn.execute(text("""
            ALTER TABLE spatial_columns 
            ADD COLUMN IF NOT EXISTS center_node_id UUID REFERENCES spatial_nodes(id);
        """))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_spatial_columns_center_node_id ON spatial_columns(center_node_id);"))

        # SpatialBeam
        print("   -> Altering spatial_beams...")
        conn.execute(text("""
            ALTER TABLE spatial_beams 
            ADD COLUMN IF NOT EXISTS start_node_id UUID REFERENCES spatial_nodes(id);
        """))
        conn.execute(text("""
            ALTER TABLE spatial_beams 
            ADD COLUMN IF NOT EXISTS end_node_id UUID REFERENCES spatial_nodes(id);
        """))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_spatial_beams_start_node_id ON spatial_beams(start_node_id);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_spatial_beams_end_node_id ON spatial_beams(end_node_id);"))

        # SpatialWall
        print("   -> Altering spatial_walls...")
        conn.execute(text("""
            ALTER TABLE spatial_walls 
            ADD COLUMN IF NOT EXISTS start_node_id UUID REFERENCES spatial_nodes(id);
        """))
        conn.execute(text("""
            ALTER TABLE spatial_walls 
            ADD COLUMN IF NOT EXISTS end_node_id UUID REFERENCES spatial_nodes(id);
        """))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_spatial_walls_start_node_id ON spatial_walls(start_node_id);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_spatial_walls_end_node_id ON spatial_walls(end_node_id);"))
        
        conn.commit()
    
    print("\n[SUCCESS] Schema migration applied.")

if __name__ == "__main__":
    apply_schema_changes()
