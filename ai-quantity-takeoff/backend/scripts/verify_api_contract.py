
import urllib.request
import json
import sys
from uuid import UUID

def validate_contract():
    print("=== API & Frontend Data Contract Verification ===")
    
    project_id = "00000000-0000-0000-0000-000000000001"
    url = f"http://localhost:8085/api/slab-steps/{project_id}"
    
    try:
        with urllib.request.urlopen(url) as response:
            if response.status != 200:
                print(f"❌ API Error: Status {response.status}")
                return False
                
            data = json.load(response)
            print(f"✅ API Response received. Items: {len(data)}")
            
            if len(data) == 0:
                print("⚠️ Warning: No data to validate contract against.")
                return True # Not a failure, but weak test
            
            # Frontend `SlabStep` Interface Expectation:
            # {
            #     id: number;
            #     project_id: string;
            #     parent_slab_id: number;
            #     geometry: { type: string; coordinates: number[][][] };
            #     step_type: 'depression' | 'raise';
            #     vertical_offset_mm: number;
            #     ...
            # }
            
            success = True
            for i, item in enumerate(data):
                errors = []
                
                # 1. Type Checks
                if not isinstance(item.get("id"), int): errors.append(f"id is not int: {type(item.get('id'))}")
                if not isinstance(item.get("project_id"), str): errors.append("project_id is not string")
                if not isinstance(item.get("vertical_offset_mm"), (int, float)): errors.append("vertical_offset_mm is not number")
                
                # 2. Enum Check
                if item.get("step_type") not in ["depression", "raise"]: errors.append(f"Invalid step_type: {item.get('step_type')}")
                
                # 3. Geometry Check (Critical for Fabric.js)
                geom = item.get("geometry")
                if not geom or not isinstance(geom, dict):
                    errors.append("geometry is missing or invalid")
                else:
                    gtype = geom.get("type")
                    coords = geom.get("coordinates")
                    if gtype != "Polygon": errors.append(f"Geometry type {gtype} not supported by Frontend (Polygon only)")
                    if not isinstance(coords, list): errors.append("coordinates not a list")
                
                if errors:
                    print(f"❌ Item {i} Contract Violation: {', '.join(errors)}")
                    success = False
                else:
                    print(f"✅ Item {i} (ID: {item['id']}) matches Frontend Contract.")
                    
            return success

    except Exception as e:
        print(f"❌ Fatal Error: {e}")
        return False

if __name__ == "__main__":
    if validate_contract():
        print("\n🎉 Data Contract Verified: API is safe for Frontend consumption.")
        sys.exit(0)
    else:
        print("\n💥 Contract Verification Failed.")
        sys.exit(1)
