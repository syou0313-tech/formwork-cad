
import asyncio
import sys
import os
from sqlalchemy import select, func

sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from app.db.database import async_session_maker
from app.models.spatial_graph import SpatialNode, SpatialEdge

async def verify_topology():
    print("[INFO] Verifying Graph Topology...")
    
    async with async_session_maker() as session:
        # Count Nodes and Edges
        result_nodes = await session.execute(select(func.count(SpatialNode.id)))
        node_count = result_nodes.scalar()
        
        result_edges = await session.execute(select(func.count(SpatialEdge.id)))
        edge_count = result_edges.scalar()
        
        print(f"   Nodes: {node_count}")
        print(f"   Edges: {edge_count}")
        
        # Check for isolated nodes (Degree = 0)
        # Check for leaf nodes (Degree = 1) - ok for walls ending
        
        # Check consistency
        if edge_count > 0 and node_count == 0:
            print("[ERROR] Edges exist but no nodes found!")
        elif edge_count > 0:
             print(f"[OK] Graph populated with {node_count} nodes and {edge_count} edges.")
             print(f"   Average degree: {2 * edge_count / node_count:.2f}")

if __name__ == "__main__":
    asyncio.run(verify_topology())
