import asyncio
import uuid
import sys
import io
import shapely.wkt
from shapely.geometry import Polygon

# Add src to path
import os
sys.path.append(os.path.join(os.path.dirname(__file__), "src"))

from src.services.export_service import ExportService
from src.services.import_service import ImportService
from src.db.models import Member, Floor

async def verify_round_trip():
    print("=== Starting DXF Round-Trip Verification ===")
    
    # 1. Create Mock Source Data
    project_id = uuid.uuid4()
    floor_id = uuid.uuid4()
    
    # Define a simple 5m x 5m wall at (10, 10)
    # WKT for a 5x5 rectangle at 10,10
    poly = Polygon([(10, 10), (15, 10), (15, 15), (10, 15), (10, 10)])
    
    source_member = {
        "id": uuid.uuid4(),
        "name": "TestWall-01",
        "type": "WALL",
        "floor_name": "1F",
        "formwork_area": 100.0,
        "concrete_volume": 50.0,
        "width": 5.0,
        "depth": 5.0,
        "pos_x": 10.0,
        "pos_y": 10.0,
        "geometry_wkt": poly.wkt
    }
    
    data = {
        "total_formwork_area": 100.0,
        "details": [source_member]
    }
    
    print(f"[1] Source Data Created: {source_member['name']} ({source_member['type']})")
    
    # 2. Export to DXF (Memory)
    try:
        print("[2] Exporting to DXF...")
        dxf_buffer = ExportService.export_dxf(data)
        dxf_content = dxf_buffer.read() # str
        print(f"    - Generated DXF Size: {len(dxf_content)} chars")
    except Exception as e:
        print(f"CRITICAL ERROR: Export failed: {e}")
        sys.exit(1)
        
    # 3. Simulate File Upload (str -> bytes)
    # The API receives bytes, calls decode. ImportService.parse_dxf takes bytes.
    # Wait, my ImportService implementation expects bytes!
    # Let's verify ImportService.parse_dxf signature.
    
    dxf_bytes = dxf_content.encode('utf-8')
    
    # 4. Import from DXF
    try:
        print("[3] Importing from DXF...")
        imported_members = ImportService.parse_dxf(dxf_bytes, project_id, floor_id)
        print(f"    - Imported Count: {len(imported_members)}")
    except Exception as e:
        print(f"CRITICAL ERROR: Import failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
        
    # 5. Verification
    if len(imported_members) != 1:
        print(f"FAILED: Expected 1 member, got {len(imported_members)}")
        sys.exit(1)
        
    imported = imported_members[0]
    print("[4] Verifying Data Integrity...")
    print(f"    Source: X={source_member['pos_x']}, Y={source_member['pos_y']}, W={source_member['width']}")
    print(f"    Imported: X={imported['pos_x']}, Y={imported['pos_y']}, W={imported['width']}")
    
    # Tolerances
    assert abs(imported['pos_x'] - source_member['pos_x']) < 0.001, "Position X Mismatch"
    assert abs(imported['pos_y'] - source_member['pos_y']) < 0.001, "Position Y Mismatch"
    assert abs(imported['width'] - source_member['width']) < 0.001, "Width Mismatch"
    assert imported['type'] == "WALL", "Type Mismatch"
    # Name might be generated like "Imp-WALL-1", which is expected.
    
    print("SUCCESS: Round-Trip Verification Passed!")
    print("    - DXF Export logic is valid.")
    print("    - DXF Import logic correctly parses R12 output.")
    print("    - Coordinate systems are consistent (m <-> mm).")

if __name__ == "__main__":
    asyncio.run(verify_round_trip())
