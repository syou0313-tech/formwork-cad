import ezdxf
import sys
import os

def verify_dxf_export(filename="test_export.dxf"):
    """
    Simulate exporting project data to DXF.
    Creates a simple drawing with layers representing 'Wall', 'Column', 'Beam'.
    """
    print(f"--- [Export Verification] Generating {filename} ---")
    try:
        doc = ezdxf.new('R2010')
        msp = doc.modelspace()

        # Create Layers
        doc.layers.new(name='WALL', dxfattribs={'color': 1}) # Red
        doc.layers.new(name='COLUMN', dxfattribs={'color': 2}) # Yellow
        doc.layers.new(name='BEAM', dxfattribs={'color': 3}) # Green

        # Add Entities (Simulation of exporting SpatialObjects)
        # Wall: Rectangle
        msp.add_lwpolyline([(0, 0), (100, 0), (100, 10), (0, 10), (0, 0)], dxfattribs={'layer': 'WALL'})
        
        # Column: Circle (or rectangle)
        msp.add_circle((150, 50), radius=20, dxfattribs={'layer': 'COLUMN'})
        
        # Beam: Line
        msp.add_line((0, 50), (100, 50), dxfattribs={'layer': 'BEAM'})
        
        # Text
        msp.add_text("Project: Formwork CAD Test", dxfattribs={'height': 5}).set_pos((0, -20))

        doc.saveas(filename)
        print(f"Successfully saved {filename}")
        return True
    except Exception as e:
        print(f"Export failed: {e}")
        return False

def verify_dxf_import(filename="test_export.dxf"):
    """
    Simulate importing CAD data from DXF.
    Reads entities and categorizes them by layer.
    """
    print(f"\n--- [Import Verification] Reading {filename} ---")
    if not os.path.exists(filename):
        print(f"File {filename} not found.")
        return False

    try:
        doc = ezdxf.readfile(filename)
        msp = doc.modelspace()

        entity_counts = {"WALL": 0, "COLUMN": 0, "BEAM": 0, "OTHER": 0}
        
        print("Iterating through entities:")
        for e in msp:
            layer = e.dxf.layer.upper()
            etype = e.dxftype()
            
            if layer in entity_counts:
                entity_counts[layer] += 1
                category = layer
            else:
                entity_counts["OTHER"] += 1
                category = "OTHER"
                
            print(f" - Found {etype} on layer '{layer}' (Category: {category})")
            
            # Additional detail check
            if etype == 'LWPOLYLINE':
                points = e.get_points()
                print(f"   -> Points: {len(points)}")
            elif etype == 'CIRCLE':
                print(f"   -> Center: {e.dxf.center}, Radius: {e.dxf.radius}")

        print("\nSummary:")
        for k, v in entity_counts.items():
            print(f"  {k}: {v}")
            
        return True

    except Exception as e:
        print(f"Import failed: {e}")
        return False

if __name__ == "__main__":
    export_success = verify_dxf_export()
    if export_success:
        import_success = verify_dxf_import()
        if import_success:
            print("\n✅ DXF Verification Successful: Read/Write proved feasible.")
            sys.exit(0)
        else:
            print("\n❌ Import Verification Failed.")
            sys.exit(1)
    else:
        print("\n❌ Export Verification Failed.")
        sys.exit(1)
