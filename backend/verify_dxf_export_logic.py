import sys
import os
from uuid import uuid4

# Add src to path
sys.path.append(os.path.join(os.path.dirname(__file__), "src"))

from src.services.export_service import ExportService

def test_dxf_export():
    print("Testing JWW(DXF) Export Logic...")
    
    # Mock Data with complex geometry (L-shaped wall)
    # WKT: Polygon ((0 0, 5 0, 5 1, 1 1, 1 5, 0 5, 0 0)) -> 5m x 5m L-shape
    mock_data = {
        "project_id": str(uuid4()),
        "total_formwork_area": 123.45,
        "total_concrete_volume": 67.89,
        "details": [
            {
                "id": str(uuid4()),
                "name": "Wall-L-01",
                "type": "WALL",
                "floor_name": "1F",
                "formwork_area": 10.5,
                "concrete_volume": 2.5,
                "geometry_wkt": "POLYGON((0 0, 5 0, 5 1, 1 1, 1 5, 0 5, 0 0))"
            },
            {
                "id": str(uuid4()),
                "name": "Col-01",
                "type": "COLUMN",
                "floor_name": "1F",
                "formwork_area": 4.0,
                "concrete_volume": 1.0,
                "geometry_wkt": "POLYGON((10 10, 10.5 10, 10.5 10.5, 10 10.5, 10 10))"
            },
            {
                "id": str(uuid4()),
                "name": "No-Geometry-Item",
                "type": "BEAM",
                "floor_name": "2F",
                "formwork_area": 5.0,
                "concrete_volume": 1.2,
                "width": 0.5,
                "depth": 0.5,
                "pos_x": 5.0,
                "pos_y": 5.0
                # No WKT, should fallback to bbox
            }
        ]
    }

    try:
        # Execute Export
        output = ExportService.export_dxf(mock_data)
        content_str = output.getvalue()
        
        # Verify Output
        print(f"Generated DXF Size: {len(content_str)} chars")
        
        # Check standard DXF R12 Header signatures
        # content_str is already str because export_dxf returns StringIO
        
        if "SECTION" not in content_str:
            print("FAILED: 'SECTION' not found in output")
            sys.exit(1)
        
        if "HEADER" not in content_str:
            print("FAILED: 'HEADER' not found in output")
            sys.exit(1)
            
        if "ENTITIES" not in content_str:
            print("FAILED: 'ENTITIES' not found in output")
            sys.exit(1)
            
        # Check Layers
        if "WALL" not in content_str:
             print("FAILED: layer 'WALL' not found")
             sys.exit(1)
             
        # Check Geometry (L-shape coords in mm: 0, 5000, etc)
        if "5000.0" not in content_str:
             print("FAILED: Metric to Millimeter conversion seems wrong (missing 5000.0)")
             sys.exit(1)

        print("SUCCESS: DXF content looks valid.")

        # --- Verify CSV Export ---
        print("Testing CSV Export Logic...")
        csv_out = ExportService.export_csv(mock_data)
        csv_content = csv_out.getvalue()
        if "Wall-L-01" not in csv_content or "10.5" not in csv_content:
            print("FAILED: CSV content missing expected data")
            sys.exit(1)
        print("SUCCESS: CSV content looks valid.")

        # --- Verify Excel Export ---
        print("Testing Excel Export Logic...")
        excel_out = ExportService.export_excel(mock_data)
        if excel_out.getbuffer().nbytes < 100:
             print("FAILED: Excel file too small")
             sys.exit(1)
        print("SUCCESS: Excel content looks valid.")
        
    except Exception as e:
        print(f"CRITICAL ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    test_dxf_export()
