import os
from fastapi.testclient import TestClient
from src.main import app
import sys

# Make sure we can import
sys.path.insert(0, ".")

client = TestClient(app)

TEST_DXF = "test_api.dxf"

def create_dummy_dxf():
    import ezdxf
    doc = ezdxf.new()
    msp = doc.modelspace()
    doc.layers.new(name='WALL')
    msp.add_line((0, 0), (10, 0), dxfattribs={'layer': 'WALL'})
    doc.saveas(TEST_DXF)

def test_analyze_hybrid_dxf():
    create_dummy_dxf()
    try:
        with open(TEST_DXF, "rb") as f:
            response = client.post(
                "/api/pdf-analysis/analyze-hybrid",
                files={"file": ("test.dxf", f, "application/dxf")},
                data={"instruction": "Calculate wall Length"}
            )
        
        print(f"Status: {response.status_code}")
        print(f"JSON: {response.json()}")
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["semantic_info"]["detected_type"] == "DXF"
        assert abs(data["calculation"]["total_length"] - 10.0) < 0.1
        
    finally:
        if os.path.exists(TEST_DXF):
            os.remove(TEST_DXF)

if __name__ == "__main__":
    test_analyze_hybrid_dxf()
