
from fastapi.testclient import TestClient
from src.main import app
import os
from unittest.mock import patch

# Try explicit kwarg or just rely on global app if needed, but standard is positional.
# If this fails, we will catch it.
try:
    client = TestClient(app=app)
except Exception:
    client = TestClient(app)

def test_analyze_hybrid_endpoint():
    with open("test_dummy.pdf", "wb") as f:
        f.write(b"%PDF-1.4 dummy content")
    
    try:
        # Mock the service to avoid actual external calls and just test the route -> response flow
        with patch("src.api.pdf_analysis.hybrid_analysis_service.process_request") as mock_process:
            mock_process.return_value = {
                "status": "success",
                "semantic_info": {"scale_ratio": 100},
                "calculation": {"total_length": 50.0}
            }
            
            response = client.post(
                "/api/pdf-analysis/analyze-hybrid",
                files={"file": ("test.pdf", open("test_dummy.pdf", "rb"), "application/pdf")},
                data={"instruction": "test instruction"}
            )
            
            print(f"Status Code: {response.status_code}")
            print(f"Response JSON: {response.json()}")
            
            if response.status_code != 200:
                print(f"Error Detail: {response.text}")
            
            assert response.status_code == 200
            data = response.json()
            # Verify keys match what Frontend expects
            assert "calculation" in data
            assert "semantic_info" in data
            print("✅ Endpoint structure verified.")

    finally:
        if os.path.exists("test_dummy.pdf"):
            os.remove("test_dummy.pdf")

if __name__ == "__main__":
    test_analyze_hybrid_endpoint()
