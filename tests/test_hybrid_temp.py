import os
import ezdxf
from src.services.hybrid_analysis_service import hybrid_analysis_service

TEST_DXF = "test_temp.dxf"

def create_dummy_dxf():
    doc = ezdxf.new()
    msp = doc.modelspace()
    
    # Add layer
    doc.layers.new(name='WALL')
    
    # Add line 1 on WALL: (0,0) -> (10,0) -> Length 10
    msp.add_line((0, 0), (10, 0), dxfattribs={'layer': 'WALL'})
    
    # Add line 2 on WALL: (0,10) -> (0,20) -> Length 10
    msp.add_line((0, 10), (0, 20), dxfattribs={'layer': 'WALL'})
    
    # Add line 3 on '0': (0,0) -> (5,5) -> Length ~7.07
    msp.add_line((0, 0), (5, 5)) 
    
    doc.saveas(TEST_DXF)

def test_dxf_analysis():
    print(f"Creating {TEST_DXF}...")
    create_dummy_dxf()
    
    print("Testing analyze_dxf_layer_length for 'WALL'...")
    try:
        length = hybrid_analysis_service.analyze_dxf_layer_length(TEST_DXF, "WALL")
        print(f"Result Length: {length}")
        
        expected = 20.0
        assert abs(length - expected) < 0.001, f"Expected {expected}, got {length}"
        print("✅ DXF Layer Analysis Passed")
        
        # Test Orchestrator
        print("Testing process_request...")
        result = hybrid_analysis_service.process_request(TEST_DXF, "Calculate Wall length")
        print(f"Orchestrator Result: {result}")
        assert result['status'] == 'success'
        assert abs(result['calculation']['total_length'] - 20.0) < 0.001
        print("✅ Orchestrator Passed")
        
    except Exception as e:
        print(f"❌ Test Failed: {e}")
        import traceback
        traceback.print_exc()
    finally:
        if os.path.exists(TEST_DXF):
            os.remove(TEST_DXF)
            print("Cleanup done.")

if __name__ == "__main__":
    test_dxf_analysis()
