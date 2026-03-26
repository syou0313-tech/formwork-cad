"""
[Topology Reconstruction Script]
Rebuilds the graph topology from spatial geometries.
logic:
1. Columns define strict Nodes (grid intersections).
2. Beams/Walls connect to these Nodes.
3. If a Beam/Wall end does not hit a Column Node, a new Node is created (e.g. secondary beam).
"""

import sys
import os
import math
import uuid
from shapely import wkb, wkt
from shapely.geometry import Point, Polygon
from geoalchemy2.shape import to_shape
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Setup path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall
from app.models.spatial_graph import SpatialNode

# Default to localhost
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

TOLERANCE_M = 0.05  # 50mm tolerance for snapping

def get_centroid(geom_element):
    """Returns (x, y) tuple from WKB geometry centroid"""
    shape = to_shape(geom_element)
    centroid = shape.centroid
    return (centroid.x, centroid.y)

def get_endpoints_from_polygon(geom_element, width_m):
    """
    Infers start/end points of a beam/wall from its polygon.
    Assumes rectangle-ish shape.
    Returns [(x1,y1), (x2,y2)]
    Simple approach: The polygon has 4 points (plus closing).
    Find the two pairs of points that are 'width' apart?
    Or simply: Use the longest axis logic?
    
    Given how seed data constructed it:
    POLYGON((x1 y1-hw, x2 y1-hw, x2 y1+hw, x1 y1+hw, ...))
    The "spine" is (x1,y1) to (x2,y2).
    Center of (p0, p3) ? No, vertex order matters.
    p0=(x1, y1-hw), p1=(x2, y1-hw), p2=(x2, y1+hw), p3=(x1, y1+hw)
    Midpoint of p0, p3 = (x1, y1) -> Start matches!
    Midpoint of p1, p2 = (x2, y1) -> End matches!
    
    So: Midpoint of (V0, Vlen-2) and (V1, V2)?
    Depends on winding order.
    Let's use a simpler heuristic:
    Get all vertices. Find the pair that is furthest apart? That's the diagonal.
    Better: Get Centroid. Find the principal axis? 
    
    Let's trust the seed order for now, or use the "Short Edge Midpoint" logic.
    For a rectangle, there are 2 short edges and 2 long edges.
    The midpoints of the short edges are the nodes.
    """
    shape = to_shape(geom_element)
    # External ring coords
    coords = list(shape.exterior.coords)
    # Remove closing point if duplicate
    if coords[0] == coords[-1]:
        coords.pop()
    
    # Needs 4 points for a rectangle
    if len(coords) != 4:
        # Fallback: Just return centroid twice (error case)
        c = shape.centroid
        return [(c.x, c.y), (c.x, c.y)]
        
    # Calculate edge lengths
    edges = []
    for i in range(4):
        p1 = coords[i]
        p2 = coords[(i+1)%4]
        dist = math.sqrt((p1[0]-p2[0])**2 + (p1[1]-p2[1])**2)
        mid = ((p1[0]+p2[0])/2, (p1[1]+p2[1])/2)
        edges.append({'len': dist, 'mid': mid})
    
    # Filter short edges (those approx equal to width)
    # Or just take the 2 shortest edges
    edges.sort(key=lambda x: x['len'])
    
    # The two shortest edges should be the "width" ends.
    # Return their midpoints.
    return [edges[0]['mid'], edges[1]['mid']]

def rebuild_topology():
    session = SessionLocal()
    print("=" * 60)
    print(">>> Rebuilding Topology (Graph Reconstruction)")
    print("=" * 60)
    
    try:
        # 1. Clear existing Nodes/Edges
        print("[1/4] Clearing existing nodes...")
        # Note: Cascade delete might handle FKs, but better update columns to NULL first to avoid constraints?
        # Actually we added FKs. If we delete nodes, FKs might error unless ON DELETE SET NULL/CASCADE via SQLAlchemy logic?
        # Default in Postgres for ADD COLUMN REFERENCES is NO ACTION (Error).
        # So we update rows to NULL first.
        session.execute(text("UPDATE spatial_columns SET center_node_id = NULL"))
        session.execute(text("UPDATE spatial_beams SET start_node_id = NULL, end_node_id = NULL"))
        session.execute(text("UPDATE spatial_walls SET start_node_id = NULL, end_node_id = NULL"))
        session.execute(text("DELETE FROM spatial_edges")) # Clear edges first to satisfy FK
        session.execute(text("DELETE FROM spatial_nodes")) 
        session.commit()
        
        # Node Cache: {(x, y, floor): node_id}
        # Keys rounded to 3 decimal places
        node_cache = {}

        def get_key(x, y, floor):
            return (round(x, 3), round(y, 3), floor)

        def find_existing_node(x, y, floor):
            # Check cache
            k = get_key(x, y, floor)
            if k in node_cache:
                return node_cache[k]
            # Simple distance check against all keys? (Slow O(N))
            # Given the scale, direct lookup with rounding is usually enough if data is clean.
            # But let's check tolerance.
            for (nx, ny, nf), nid in node_cache.items():
                if nf == floor:
                    dist = math.sqrt((nx-x)**2 + (ny-y)**2)
                    if dist < TOLERANCE_M:
                        return nid
            return None

        # 2. Process Columns (The Anchors)
        print("[2/4] Processing Columns...")
        columns = session.query(SpatialColumn).all()
        for col in columns:
            if not col.geometry: continue
            
            cx, cy = get_centroid(col.geometry)
            # Create Node
            node = SpatialNode(
                id=uuid.uuid4(),
                project_id=col.project_id,
                x=cx, y=cy, z=col.floor_level_mm or 0, 
                geometry=f'POINTZ({cx} {cy} {col.floor_level_mm or 0})',
                floor=col.floor,
                is_fixed=True
            )
            session.add(node)
            session.flush() # Get ID
            
            col.center_node_id = node.id
            node_cache[get_key(cx, cy, col.floor)] = node.id
        
        print(f"   -> Created {len(node_cache)} column nodes.")
        
        # 3. Process Beams
        print("[3/4] Processing Beams...")
        beams = session.query(SpatialBeam).all()
        new_node_count = 0
        
        for beam in beams:
            if not beam.geometry: continue
            
            # Width needed for heuristic
            width_m = beam.width_mm / 1000.0
            endpoints = get_endpoints_from_polygon(beam.geometry, width_m)
            
            node_ids = []
            for (ex, ey) in endpoints:
                nid = find_existing_node(ex, ey, beam.floor)
                if not nid:
                    # Create new node (Secondary joint)
                    node = SpatialNode(
                        id=uuid.uuid4(),
                        project_id=beam.project_id,
                        x=ex, y=ey, z=beam.floor_level_mm or 0,
                        geometry=f'POINTZ({ex} {ey} {beam.floor_level_mm or 0})',
                        floor=beam.floor,
                        is_fixed=False # Implicit node
                    )
                    session.add(node)
                    session.flush()
                    
                    nid = node.id
                    node_cache[get_key(ex, ey, beam.floor)] = nid
                    new_node_count += 1
                node_ids.append(nid)
            
            beam.start_node_id = node_ids[0]
            beam.end_node_id = node_ids[1]
            
        print(f"   -> Processed beams. Created {new_node_count} new connection nodes.")

        # 4. Process Walls
        print("[4/4] Processing Walls...")
        walls = session.query(SpatialWall).all()
        wall_node_count = 0
        
        for wall in walls:
            if not wall.geometry: continue
            
            width_m = wall.thickness_mm / 1000.0
            endpoints = get_endpoints_from_polygon(wall.geometry, width_m)
            
            node_ids = []
            for (ex, ey) in endpoints:
                nid = find_existing_node(ex, ey, wall.floor)
                if not nid:
                    node = SpatialNode(
                        id=uuid.uuid4(),
                        project_id=wall.project_id,
                        x=ex, y=ey, z=wall.floor_level_mm or 0,
                        geometry=f'POINTZ({ex} {ey} {wall.floor_level_mm or 0})',
                        floor=wall.floor,
                        is_fixed=False
                    )
                    session.add(node)
                    session.flush()
                    nid = node.id
                    node_cache[get_key(ex, ey, wall.floor)] = nid
                    wall_node_count += 1
                node_ids.append(nid)
            
            wall.start_node_id = node_ids[0]
            wall.end_node_id = node_ids[1]
            
        print(f"   -> Processed walls. Created {wall_node_count} new connection nodes.")

        # 5. Snap Geometries to Nodes (The "Gap Fix")
        print("[5/5] Snapping polygon geometries to nodes...")
        # Since we trust the Nodes now, we should stretch the Beams/Walls to reach them.
        session.flush() # Ensure FKs are set
        
        # 5a. Snap Beams
        beams = session.query(SpatialBeam).all()
        for beam in beams:
             if not beam.start_node_id or not beam.end_node_id: continue
             # Logic: Re-generate rectangle from Node-to-Node line + width
             # Get Node coords
             n1 = session.query(SpatialNode).get(beam.start_node_id)
             n2 = session.query(SpatialNode).get(beam.end_node_id)
             if not n1 or not n2: continue
             
             # Calculate vector
             dx = n2.x - n1.x
             dy = n2.y - n1.y
             length = math.sqrt(dx*dx + dy*dy)
             if length < 0.001: continue
             
             # Normal vector (normalized)
             nx = -dy / length
             ny = dx / length
             
             half_w = (beam.width_mm / 1000.0) / 2
             
             # 4 Corners
             # P1: Start + Normal * hw
             # P2: End + Normal * hw
             # P3: End - Normal * hw
             # P4: Start - Normal * hw
             
             p1x, p1y = n1.x + nx * half_w, n1.y + ny * half_w
             p2x, p2y = n2.x + nx * half_w, n2.y + ny * half_w
             p3x, p3y = n2.x - nx * half_w, n2.y - ny * half_w
             p4x, p4y = n1.x - nx * half_w, n1.y - ny * half_w
             
             # Create WKT Polygon
             wkt_poly = f"POLYGON(({p1x} {p1y}, {p2x} {p2y}, {p3x} {p3y}, {p4x} {p4y}, {p1x} {p1y}))"
             beam.geometry = wkt_poly
        
        # 5b. Snap Walls (Same logic)
        walls = session.query(SpatialWall).all()
        for wall in walls:
             if not wall.start_node_id or not wall.end_node_id: continue
             n1 = session.query(SpatialNode).get(wall.start_node_id)
             n2 = session.query(SpatialNode).get(wall.end_node_id)
             if not n1 or not n2: continue
             
             dx = n2.x - n1.x
             dy = n2.y - n1.y
             length = math.sqrt(dx*dx + dy*dy)
             if length < 0.001: continue
             
             nx = -dy / length
             ny = dx / length
             half_w = (wall.thickness_mm / 1000.0) / 2
             
             p1x, p1y = n1.x + nx * half_w, n1.y + ny * half_w
             p2x, p2y = n2.x + nx * half_w, n2.y + ny * half_w
             p3x, p3y = n2.x - nx * half_w, n2.y - ny * half_w
             p4x, p4y = n1.x - nx * half_w, n1.y - ny * half_w
             
             wkt_poly = f"POLYGON(({p1x} {p1y}, {p2x} {p2y}, {p3x} {p3y}, {p4x} {p4y}, {p1x} {p1y}))"
             wall.geometry = wkt_poly
        
        print("   -> Geometries snapped to topology nodes.")
        
        session.commit()
        print("\n[SUCCESS] Topology Reconstruction Complete.")
    
    except Exception as e:
        session.rollback()
        print(f"\n[ERROR] during topology rebuild: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    rebuild_topology()
