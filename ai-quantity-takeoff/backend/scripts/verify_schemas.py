import sys
import os
from uuid import uuid4
from typing import Union

# Add backend to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from app.schemas.member_master_schemas import MemberMasterResponse
from app.schemas.graph_schemas import NodeSchema, EdgeSchema

def test_member_master():
    print("Testing MemberMasterResponse...")
    base_data = {
        "member_code": "C1",
        "member_type": "column",
        "project_id": uuid4()
    }
    
    # Test Int
    m1 = MemberMasterResponse(id=1, **base_data)
    print("  ✅ Int ID OK")
    
    # Test UUID
    m2 = MemberMasterResponse(id=uuid4(), **base_data)
    print("  ✅ UUID ID OK")
    
    # Test Str
    m3 = MemberMasterResponse(id=str(uuid4()), **base_data)
    print("  ✅ Str ID OK")

def test_graph_schemas():
    print("Testing Graph Schemas...")
    
    # Node
    n_data = {"x": 0, "y": 0, "z": 0, "type": "column"}
    NodeSchema(id=1, **n_data)
    NodeSchema(id=uuid4(), **n_data)
    NodeSchema(id="some-id", **n_data)
    print("  ✅ NodeSchema ID types OK")

    # Edge
    e_data = {"type": "beam"}
    EdgeSchema(id=1, start_node_id=1, end_node_id=2, **e_data)
    EdgeSchema(id=uuid4(), start_node_id=uuid4(), end_node_id=uuid4(), **e_data)
    EdgeSchema(id="e1", start_node_id="n1", end_node_id="n2", **e_data)
    print("  ✅ EdgeSchema ID types OK")

if __name__ == "__main__":
    try:
        test_member_master()
        test_graph_schemas()
        print("\n🎉 ALL SCHEMA TESTS PASSED")
    except Exception as e:
        print(f"\n❌ SCHEMA TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
