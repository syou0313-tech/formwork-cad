import asyncio
import sys
import os
from uuid import UUID

# Add backend directory to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from app.db.database import async_session_maker
from app.services.graph_service import GraphService
from app.api.endpoints.spatial_graph import NodeResponse, EdgeResponse, GraphResponse

async def debug_fetch():
    print("🚀 Starting Debug Fetch...")
    project_id = UUID("00000000-0000-0000-0000-000000000001")
    
    async with async_session_maker() as session:
        service = GraphService(session)
        try:
            print("1. Calling get_project_graph...")
            nodes, edges = await service.get_project_graph(project_id)
            print(f"   ✅ Got {len(nodes)} nodes and {len(edges)} edges.")
            
            print("2. Serializing Nodes...")
            serialized_nodes = []
            for n in nodes:
                try:
                    sn = NodeResponse(
                        id=n.id, x=n.x, y=n.y, z=n.z, is_fixed=n.is_fixed, floor=n.floor
                    )
                    serialized_nodes.append(sn)
                except Exception as e:
                    print(f"   ❌ Error serializing node {n.id}: {e}")
                    raise e
            print(f"   ✅ Serialized {len(serialized_nodes)} nodes.")

            print("3. Serializing Edges...")
            serialized_edges = []
            for e in edges:
                try:
                    # Debug properties content
                    # print(f"Edge {e.id} props type: {type(e.properties)} val: {e.properties}")
                    
                    se = EdgeResponse(
                        id=e.id, 
                        start_node_id=e.start_node_id, 
                        end_node_id=e.end_node_id, 
                        type=str(e.type), # Force string conversion just in case
                        properties=e.properties or {}
                    )
                    serialized_edges.append(se)
                except Exception as e:
                    print(f"   ❌ Error serializing edge {e.id}: {e}")
                    print(f"      Edge data: type={e.type}, props={e.properties}")
                    raise e
            print(f"   ✅ Serialized {len(serialized_edges)} edges.")
            
            resp = GraphResponse(nodes=serialized_nodes, edges=serialized_edges)
            print("🎉 Success! GraphResponse constructed.")
            
            # Test JSON serialization (The Step 4 of validation)
            print("4. Testing JSON Serialization...")
            try:
                # Try Pydantic v2 dump
                json_output = resp.model_dump_json()
                print("   ✅ Pydantic v2 serialization success.")
            except AttributeError:
                # Try Pydantic v1
                json_output = resp.json()
                print("   ✅ Pydantic v1 serialization success.")
            except Exception as e:
                print(f"   ❌ JSON Serialization Failed: {e}")
                raise e

            
        except Exception as e:
            print("💥 CRITICAL FAILURE causing 500 Error:")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(debug_fetch())
