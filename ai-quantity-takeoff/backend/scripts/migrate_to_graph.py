import asyncio
import sys
import os
import math
from uuid import uuid4

# Add backend directory to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from sqlalchemy import select
from geoalchemy2.shape import to_shape
from geoalchemy2.elements import WKTElement
from shapely.geometry import Polygon, LineString, Point
from shapely.ops import orient

from app.db.database import async_session_maker
from app.models.spatial import SpatialWall, SpatialBeam, SpatialColumn
from app.models.spatial_graph import SpatialNode, SpatialEdge, EdgeType
from app.services.graph_service import GraphService

async def migrate_data():
    print("[INFO] Starting Migration: Polygon -> Graph")
    
    async with async_session_maker() as session:
        graph_service = GraphService(session)
        
        # 1. Fetch Walls
        print("   Fetching SpatialWalls...")
        result = await session.execute(select(SpatialWall))
        walls = result.scalars().all()
        print(f"   Found {len(walls)} walls.")
        
        # 2. Fetch Beams
        print("   Fetching SpatialBeams...")
        result = await session.execute(select(SpatialBeam))
        beams = result.scalars().all()
        print(f"   Found {len(beams)} beams.")

        # 3. Fetch Columns (NEW)
        print("   Fetching SpatialColumns...")
        result = await session.execute(select(SpatialColumn))
        columns = result.scalars().all()
        print(f"   Found {len(columns)} columns.")
        
        total_nodes_created = 0
        total_edges_created = 0

        # --- Migration Logic for Columns (Treat as Nodes) ---
        for col in columns:
            try:
                geom = to_shape(col.geometry)
                # Columns are typically Polygons (profiles) or Points.
                # Use centroid.
                centroid = geom.centroid
                
                z_base = (col.floor_level_mm or 0) / 1000.0
                z_offset = (col.z_offset_mm or 0) / 1000.0
                z = z_base + z_offset

                # Create Node directly
                node = await graph_service.create_or_snap_node(
                    col.project_id, centroid.x, z, centroid.y, tolerance_mm=10
                )
                total_nodes_created += 1
                
            except Exception as e:
                print(f"[ERROR] Error migrating Column {col.id}: {e}")
        
        # --- Migration Logic for Walls ---
        for wall in walls:
            try:
                geom = to_shape(wall.geometry)
                if not isinstance(geom, Polygon):
                    print(f"[WARN]  Skipping Wall {wall.id}: Not a Polygon")
                    continue
                
                start_pt, end_pt = extract_centerline(geom)
                
                # Z coordinate: wall.floor_level_mm + wall.z_offset_mm (in meters)
                z_base = (wall.floor_level_mm or 0) / 1000.0
                z_offset = (wall.z_offset_mm or 0) / 1000.0
                z = z_base + z_offset # Base height for the wall bottom
                
                # Create Nodes (Auto-Snap)
                node_start = await graph_service.create_or_snap_node(
                    wall.project_id, start_pt[0], z, start_pt[1], tolerance_mm=50
                )
                node_end = await graph_service.create_or_snap_node(
                    wall.project_id, end_pt[0], z, end_pt[1], tolerance_mm=50
                )
                
                if node_start.id == node_end.id:
                    print(f"[WARN]  Skipping Wall {wall.id}: Length too short (snapped to same node)")
                    continue

                # Create Edge
                props = {
                    "source_id": wall.id,
                    "thickness_mm": wall.thickness_mm,
                    "height_mm": wall.height_mm,
                    "member_name": wall.member_name
                }
                
                await graph_service.create_edge(wall.project_id, node_start, node_end, EdgeType.WALL, props)
                total_edges_created += 1
                
            except Exception as e:
                print(f"[ERROR] Error migrating Wall {wall.id}: {e}")

        # --- Migration Logic for Beams ---
        for beam in beams:
            try:
                geom = to_shape(beam.geometry)
                if not isinstance(geom, Polygon):
                    print(f"[WARN]  Skipping Beam {beam.id}: Not a Polygon")
                    continue

                start_pt, end_pt = extract_centerline(geom)
                
                z_base = (beam.floor_level_mm or 0) / 1000.0
                z_offset = (beam.z_offset_mm or 0) / 1000.0
                z = z_base + z_offset
                
                node_start = await graph_service.create_or_snap_node(
                    beam.project_id, start_pt[0], z, start_pt[1], tolerance_mm=50
                )
                node_end = await graph_service.create_or_snap_node(
                    beam.project_id, end_pt[0], z, end_pt[1], tolerance_mm=50
                )

                if node_start.id == node_end.id:
                    print(f"[WARN]  Skipping Beam {beam.id}: Length too short")
                    continue

                props = {
                    "source_id": beam.id,
                    "width_mm": beam.width_mm,
                    "height_mm": beam.height_mm,
                    "member_name": beam.member_name
                }
                
                await graph_service.create_edge(beam.project_id, node_start, node_end, EdgeType.BEAM, props)
                total_edges_created += 1
                
            except Exception as e:
                print(f"[ERROR] Error migrating Beam {beam.id}: {e}")

        await session.commit()
        print(f"[INFO] Migration Complete. Created {total_nodes_created} nodes (from columns) and {total_edges_created} edges.")


def extract_centerline(polygon: Polygon):
    """
    ポリゴン（矩形と仮定）から中心線を抽出する。
    長辺の中点同士を結ぶ線を返す。
    Returns: ((x1, y1), (x2, y2))
    """
    rect = polygon.minimum_rotated_rectangle
    if rect.geom_type != 'Polygon':
        # Fallback for degenerate polygons
        return list(polygon.coords)[0], list(polygon.coords)[0]
        
    coords = list(rect.exterior.coords)
    # coords is usually 5 points (closing loop): p0, p1, p2, p3, p0
    # Edges: (p0-p1), (p1-p2), (p2-p3), (p3-p0)
    
    edge_lengths = []
    edges = []
    for i in range(4):
        p_a = coords[i]
        p_b = coords[i+1]
        dist = math.hypot(p_b[0] - p_a[0], p_b[1] - p_a[1])
        edge_lengths.append(dist)
        edges.append((p_a, p_b))
        
    # Find indices of the two shortest edges (the "width" ends of the wall)
    # The centerline connects the midpoints of these two shortest edges.
    
    # Sort edges by length
    sorted_edges = sorted(enumerate(edge_lengths), key=lambda x: x[1])
    # Take top 2 smallest (indices)
    idx1 = sorted_edges[0][0]
    idx2 = sorted_edges[1][0]
    
    # Calculate midpoints
    mid1 = midpoint(edges[idx1][0], edges[idx1][1])
    mid2 = midpoint(edges[idx2][0], edges[idx2][1])
    
    return mid1, mid2

def midpoint(p1, p2):
    return ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)

if __name__ == "__main__":
    asyncio.run(migrate_data())
