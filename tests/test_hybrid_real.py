
import os
import ezdxf
from src.services.hybrid_analysis_service import hybrid_analysis_service

# Create a dummy DXF for testing
TEST_DXF = "test_gemini.dxf"

def create_dummy_dxf():
    doc = ezdxf.new()
    msp = doc.modelspace()
    doc.layers.new(name='COLUMN')
    # Add a square column 0.5x0.5 perimeter=2.0
    msp.add_lwpolyline([(0,0), (0.5,0), (0.5,0.5), (0,0.5)], close=True, dxfattribs={'layer': 'COLUMN'})
    doc.saveas(TEST_DXF)

def test_gemini_integration():
    create_dummy_dxf()
    
    print("\n--- Test 1: DXF Column Analysis ---")
    instruction = "I need to know the total length of the perimeter of all columns."
    print(f"Instruction: {instruction}")
    
    try:
        result = hybrid_analysis_service.process_request(TEST_DXF, instruction)
        print("Result:", result)
        
        info = result.get('semantic_info', {})
        target = info.get('target_layer')
        
        # Verification
        if target == 'COLUMN':
            print("Gemini correctly identified layer 'COLUMN'")
        else:
            print(f"Gemini identified layer '{target}' (Expected 'COLUMN')")
            
        length = result.get('calculation', {}).get('total_length', 0)
        # Expected: 2.0 (perimeter of 0.5x0.5 square)
        if abs(length - 2.0) < 0.1:
             print(f"Calculation Logic confirmed: {length}")
        else:
             print(f"Calculation Logic discrepancy: {length} (Expected ~2.0)")

    except Exception as e:
        print(f"Error during processing: {e}")
    finally:
        if os.path.exists(TEST_DXF):
            os.remove(TEST_DXF)

if __name__ == "__main__":
    test_gemini_integration()
